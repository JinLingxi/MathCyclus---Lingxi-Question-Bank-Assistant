"""Smoke-test the unified AI data factory surface without touching the formal DB."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import fitz
from streamlit.testing.v1 import AppTest


def main() -> int:
    project_root = Path(__file__).resolve().parents[1]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from services import database_service, pdf_import_service

    with tempfile.TemporaryDirectory(prefix="mathcyclus_factory_ui_") as temp_dir:
        root = Path(temp_dir)
        jobs_root = root / "jobs"
        database_path = root / "factory.sqlite3"
        with closing(sqlite3.connect(database_path)) as conn:
            conn.executescript(Path(database_service.SCHEMA_PATH).read_text(encoding="utf-8"))
        source_pdf = root / "factory-smoke.pdf"
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), "1. Find the value of x")
            document.save(source_pdf)

        seed_id = "factory_ui_smoke"
        seed_name = "review-existing.pdf"
        pdf_import_service.create_pdf_import_job(
            source_pdf, jobs_root=jobs_root, job_id=seed_id, source_type="pdf_misc",
            parser_mode="local", original_name=seed_name,
        )
        script = "from question_bank_app import page_tools\npage_tools()"
        with (patch.object(database_service, "DEFAULT_DATABASE_PATH", str(database_path)),
              patch.object(pdf_import_service, "DEFAULT_JOBS_ROOT", jobs_root)):
            app = AppTest.from_string(script, default_timeout=30)
            app.session_state["tools_subpage"] = "ai_data_factory"
            app.run()
            assert not app.exception and not app.error, (app.exception, app.error)
            assert any(item.label == "已用时" for item in app.metric)
            assert any("Asset" in str(item.value) and "Pipeline" in str(item.value) for item in app.markdown)

            app.radio(key="factory_source_mode").set_value("本机 PDF 路径").run()
            app.text_input(key="factory_local_pdf_path").set_value(str(source_pdf)).run()
            app.button(key="factory_create_job").click().run()
            assert not app.exception and not app.error, (app.exception, [item.value for item in app.error])
            jobs = pdf_import_service.list_pdf_import_jobs(jobs_root)
            assert len(jobs) == 2, jobs
            new_job = next(item for item in jobs if item["job_id"] != seed_id)
            assert new_job["original_name"] == source_pdf.name, new_job

            app.selectbox(key="factory_selected_job").set_value(seed_id).run()
            app.button(key=f"factory_open_review_{seed_id}").click().run()
            assert not app.exception and not app.error, (app.exception, [item.value for item in app.error])
            assert app.session_state["tools_subpage"] == "ai_data_factory_review"
            assert any(item.label == "题目候选" and seed_id in item.key for item in app.selectbox)
            assert any(seed_name in str(item.value) for item in app.caption)
            assert not any(item.key == "sqlite_pdf_import_selected_job" for item in app.selectbox)

            next(item for item in app.button if "返回 AI 题目数据工厂" in item.label).click().run()
            assert not app.exception and not app.error, (app.exception, [item.value for item in app.error])
            assert app.selectbox(key="factory_selected_job").value == seed_id
        with closing(sqlite3.connect(database_path)) as conn:
            assert conn.execute("SELECT COUNT(*) FROM question").fetchone()[0] == 0
    print("factory_local_pdf_and_selected_job_review=ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
