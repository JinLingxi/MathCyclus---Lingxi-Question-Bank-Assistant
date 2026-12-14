"""Run the benchmark's Streamlit server with navigation profiling enabled."""

from __future__ import annotations

import cProfile
import json
import os
import pstats
import runpy
import sys
from pathlib import Path
from threading import Event, Thread, get_ident, local
from collections import Counter
from time import perf_counter

PHASES = {
    "schema_check": ("_runtime_database_schema_status",),
    "availability": ("get_question_bank_availability",),
    "browse": ("render_sqlite_readonly_browse_preview",),
    "facets": ("list_question_filter_options",),
    "page_query": ("list_questions_page",),
    "export_panel": ("_db_preview_render_source_export_panel",),
    "card_data_and_preview": ("_db_preview_question_payload",),
    "preview_render": ("render_question_preview",),
    "statistics_data": ("get_statistics_from_sqlite",),
    "statistics_headline": ("get_statistics_headline_from_sqlite",),
    "statistics_questions": ("_sqlite_question_rows",),
    "statistics_relations": ("_sqlite_relation_statistics",),
    "statistics_revisions": ("_sqlite_revision_rows",),
    "statistics_legacy_activity": ("_merge_legacy_calendar_activity",),
    "statistics_charts": ("generate_heatmap_html", "generate_activity_curve_html", "generate_distribution_overview_html"),
}


def main() -> None:
    run_state = local()
    import streamlit as st
    from streamlit.runtime.scriptrunner.script_runner import ScriptRunner

    original = ScriptRunner._run_script
    markdown = st.markdown
    markers = {
        'class="mc-db-browse-anchor"': "route",
        'class="mc-db-browse-left-anchor"': "facets_ready",
        'class="mc-db-result-summary"': "results_ready",
        "### 全局浏览与编辑": "heading",
        "class='mc-db-browse-title'": "first_card",
        'class="mc-db-source-export-anchor"': "export_controls",
        "### 📊 数据统计": "statistics_route",
        'class="stats-source-row"': "statistics_source_ready",
        'class="stats-chart-title"': "statistics_charts_started",
    }

    def mark(body, *args, **kwargs):
        if isinstance(body, str):
            phases = getattr(run_state, "phases", None)
            if phases is not None:
                for marker, name in markers.items():
                    if name not in phases and marker in body:
                        phases[name] = round((perf_counter() - run_state.started) * 1000, 1)
        return markdown(body, *args, **kwargs)

    def profile(runner, rerun_data):
        ident = get_ident()
        stopped = Event()
        samples = Counter()

        def sample():
            while not stopped.wait(0.04):
                frame = sys._current_frames().get(ident)
                stack = []
                while frame and len(stack) < 70:
                    code = frame.f_code
                    stack.append(f"{Path(code.co_filename).name}:{frame.f_lineno}({code.co_name})")
                    frame = frame.f_back
                samples[tuple(stack[:6] + [s for s in stack[6:] if s.startswith("question_bank_app.py")])] += 1

        sampler = None
        if os.environ.get("MATHCYCLUS_PROFILE_STACKS") == "1":
            sampler = Thread(target=sample, daemon=True)
            sampler.start()
        profiler = cProfile.Profile()
        run_state.phases = {}
        run_state.started = perf_counter()
        try:
            return profiler.runcall(original, runner, rerun_data)
        finally:
            if sampler:
                stopped.set()
                sampler.join()
            stats = pstats.Stats(profiler).stats
            by_name = {}
            for (_, _, name), (_, _, _, cumulative, _) in stats.items():
                by_name[name] = by_name.get(name, 0) + cumulative
            if "route" in run_state.phases or "statistics_route" in run_state.phases:
                result = {phase: round(sum(by_name.get(name, 0) for name in names) * 1000, 1)
                          for phase, names in PHASES.items()}
                result["compile"] = round(by_name.get("<built-in method builtins.compile>", 0) * 1000, 1)
                result["milestones"] = run_state.phases
                if sampler:
                    result["samples"] = samples.most_common(8)
                result["hot"] = [
                    [f"{Path(file).name}:{line}({name})", round(self_time * 1000, 1)]
                    for (file, line, name), (_, _, self_time, _, _) in
                    sorted(stats.items(), key=lambda item: item[1][2], reverse=True)[:8]
                ]
                print("MATHCYCLUS_PROFILE " + json.dumps(result), flush=True)

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if database := os.environ.get("MATHCYCLUS_BENCH_DB"):
        from services import database_service

        database_service.DEFAULT_DATABASE_PATH = database
        if os.environ.get("MATHCYCLUS_BENCH_BROWSE_CACHE") == "1":
            from services import formal_read_cache

            snapshot = Path(database).resolve()
            if snapshot.parent != Path(__file__).resolve().parents[1] / "data" / "smoke":
                raise ValueError("The cache benchmark requires an isolated snapshot.")
            formal_read_cache.TARGET = snapshot
            formal_read_cache.CACHE = snapshot.with_suffix(".cache")
    st.markdown = mark
    ScriptRunner._run_script = profile
    runpy.run_module("streamlit", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--launch"]:
        launcher = runpy.run_path(str(Path(__file__).resolve().parents[1] / "启动程序.py"))
        database = os.environ.get("MATHCYCLUS_BENCH_DB")
        migration = ("--status-only", "--db", database) if database else ("--apply",)
        raise SystemExit(launcher["main"](
            sys.argv[2:], server_runner=Path(__file__).resolve(), migration_args=migration,
        ))
    main()
