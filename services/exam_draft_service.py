"""Local snapshots of the exam workbench, separate from the formal question bank."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

from services.database_service import BASE_DIR


EXAM_DRAFT_PATH = Path(BASE_DIR) / "data" / "exam_drafts.sqlite3"
FORMAT_VERSION = 1
EXAM_SETTING_KEYS = (
    "smart_exam_subjects", "smart_exam_difficulty_preset", "smart_exam_target_count", "smart_exam_inherit",
    "smart_exam_operation", "smart_exam_use_quotas", "smart_exam_quota_single_choice", "smart_exam_quota_multiple_choice",
    "smart_exam_quota_fill_blank", "smart_exam_quota_solution", "smart_exam_quota_other", "smart_exam_intent",
    "smart_exam_unknown", "smart_exam_basis", "smart_exam_unknown_limit", "smart_exam_range", "smart_exam_difficulty",
    "smart_exam_limit", "smart_exam_seed", "smart_exam_excluded", "ai_exam_subjects", "ai_exam_diff_val", "ai_exam_intent",
    "db_browse_keyword", "db_browse_keyword_input", "db_browse_search_active", "db_browse_year", "db_browse_chapter",
    "db_browse_merge_chapters",
    "db_browse_source_kind", "db_browse_paper_series", "db_browse_source", "db_browse_source_question_number",
    "db_browse_type_id", "db_browse_difficulty",
    "db_browse_task_stars", "db_browse_task_thinking", "db_browse_task_calculation",
    "db_browse_task_integration", "db_browse_task_information", "db_browse_task_scope",
    "db_browse_literacy", "db_browse_literacy_aux", "db_browse_literacy_status",
    "exam_taxonomy_knowledge", "exam_taxonomy_method", "exam_taxonomy_mode", "exam_taxonomy_part",
)


def capture_exam_settings(state) -> dict:
    return {key: state[key] for key in EXAM_SETTING_KEYS if key in state}


def capture_exam_workspace(state) -> dict:
    blocks = []
    for block in state.get("exam_blocks", []):
        kind = block["type"]
        block_id = str(block["id"])
        if kind == "question":
            # A materialized SQLite question may point into a temporary typesetting cache.
            ref = str(block.get("selection_ref") or block["path"])
            kept = {"id": block_id, "type": kind, "path": ref, "selection_ref": ref}
            if "score" in block:
                kept["score"] = block["score"]
        else:
            kept = {"id": block_id, "type": kind,
                    "title": state.get(f"blk_title_{block_id}", block.get("title", "")),
                    "content": state.get(f"blk_content_{block_id}", block.get("content", ""))}
        blocks.append(kept)
    initial = state.get("smart_exam_draft_to_restore")
    plan = state.get("smart_exam_plan")
    if plan:
        initial = {key: plan[key] for key in ("scope", "signature", "refs", "operation", "excluded", "locked") if key in plan}
        initial["question_ids"] = [row["question_id"] for row in plan["result"]["rows"]]
    return {
        "format_version": FORMAT_VERSION,
        "theme": state.get("exam_theme_select") or state.get("exam_theme") or "练习类模板",
        "stage": state.get("exam_mode_stage", "selection"),
        "source": state.get("exam_selection_source", ""),
        "target_count": int(state.get("exam_q_count_input", 10)),
        "basket": list(state.get("exam_selected_qs", [])),
        "blocks": blocks,
        "output_name": state.get("exam_export_filename") or state.get("exam_draft_output_name", ""),
        "smart_active": bool(state.get("ai_exam_active")),
        "settings": {**state.get("exam_draft_settings", {}), **capture_exam_settings(state)},
        "initial": initial,
        "blueprint": state.get("exam_blueprint"),
    }


def restore_exam_workspace(state, workspace: dict) -> None:
    if workspace.get("format_version") != FORMAT_VERSION:
        raise ValueError("此组卷草稿的格式版本不受支持。")
    settings = {key: workspace["settings"][key] for key in EXAM_SETTING_KEYS if key in workspace["settings"]}
    if settings.get("db_browse_chapter") not in (None, "", "全部板块"):
        settings.setdefault("db_browse_merge_chapters", False)
    if "smart_exam_range" in settings:
        settings["smart_exam_range"] = tuple(settings["smart_exam_range"])
    blueprint = workspace.get("blueprint")
    if blueprint:
        from services.exam_blueprint import normalize
        blueprint = {"name": str(blueprint["name"]), "rows": normalize(blueprint["rows"])}
    restored = {
        "exam_blueprint": blueprint, "exam_show_blueprint": bool(blueprint),
        "bp_next": "本次已启用" if blueprint else "自定义",
        **settings, "exam_theme": workspace["theme"], "exam_theme_select": workspace["theme"],
        "exam_mode_stage": workspace["stage"], "exam_selection_source": workspace["source"],
        "exam_draft_source": workspace["source"], "exam_q_count_input": workspace["target_count"],
        "_count_widget": workspace["target_count"], "exam_selected_qs": workspace["basket"],
        "exam_blocks": workspace["blocks"], "exam_draft_output_name": workspace["output_name"],
        "ai_exam_active": workspace["smart_active"], "exam_draft_settings": settings,
        "smart_exam_draft_to_restore": workspace.get("initial"), "exam_basket_open": False,
    }
    if workspace["stage"] not in {"selection", "typesetting"} or not isinstance(workspace["blocks"], list):
        raise ValueError("草稿的选题阶段或排版结构无效。")
    for key in list(state.keys()):
        if (key in EXAM_SETTING_KEYS or str(key).startswith(("smart_exam_", "blk_title_", "blk_content_"))
                or key in {"exam_export_filename", "exam_pending_count", "exam_expanded_q"}):
            state.pop(key, None)
    for key in ("exam_swap_undo","_swap_context","_swap_batch"):
        state.pop(key, None)
    state.update(restored)


def _open_readonly(path: Path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)


def list_exam_drafts(path: Path = EXAM_DRAFT_PATH) -> list[dict]:
    if not path.is_file():
        return []
    with closing(_open_readonly(path)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("""
            SELECT draft_id,name,revision,updated_at,
                   json_array_length(workspace,'$.basket') question_count,
                   json_array_length(workspace,'$.initial.question_ids') initial_count
            FROM exam_draft ORDER BY updated_at DESC,draft_id
        """)]


def load_exam_draft(draft_id: str, path: Path = EXAM_DRAFT_PATH) -> dict:
    if not path.is_file():
        raise ValueError("找不到这份组卷草稿。")
    with closing(_open_readonly(path)) as conn:
        row = conn.execute("SELECT name,revision,workspace FROM exam_draft WHERE draft_id=?", (draft_id,)).fetchone()
    if row is None:
        raise ValueError("找不到这份组卷草稿。")
    name, revision, document = row
    workspace = json.loads(document)
    if workspace.get("format_version") != FORMAT_VERSION:
        raise ValueError("此组卷草稿的格式版本不受支持。")
    return {"draft_id": draft_id, "name": name, "revision": revision, "workspace": workspace}


def save_exam_draft(name: str, workspace: dict, *, draft_id: str | None = None,
                    revision: int | None = None, path: Path = EXAM_DRAFT_PATH) -> dict:
    name = name.strip()
    if not 1 <= len(name) <= 100:
        raise ValueError("草稿名称需要 1 到 100 个字符。")
    if workspace.get("format_version") != FORMAT_VERSION:
        raise ValueError("组卷草稿格式无效。")
    document = json.dumps(workspace, ensure_ascii=False, allow_nan=False)
    now = datetime.now().isoformat(timespec="microseconds")
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS exam_draft (
                draft_id TEXT PRIMARY KEY, name TEXT NOT NULL, revision INTEGER NOT NULL,
                updated_at TEXT NOT NULL, workspace TEXT NOT NULL
            )
        """)
        if draft_id is None:
            draft_id, revision = uuid.uuid4().hex, 1
            conn.execute("INSERT INTO exam_draft VALUES (?,?,?,?,?)", (draft_id, name, revision, now, document))
        else:
            changed = conn.execute("""
                UPDATE exam_draft SET name=?,updated_at=?,workspace=?,revision=revision+1
                WHERE draft_id=? AND revision=?
            """, (name, now, document, draft_id, revision)).rowcount
            if changed != 1:
                raise ValueError("这份草稿已在另一窗口更新。可重新打开最新版本，或把当前工作另存为新草稿。")
            revision += 1
    return {"draft_id": draft_id, "name": name, "revision": revision}
