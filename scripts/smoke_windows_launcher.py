from __future__ import annotations

import json
import runpy
import subprocess
from pathlib import Path
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    launcher = runpy.run_path(str(PROJECT_ROOT / "启动程序.py"))
    run = launcher["main"]
    checks = []

    batch = (PROJECT_ROOT / "启动程序.bat").read_text(encoding="ascii")
    checks.append({"name": "batch_forwards_to_same_name_python_script", "ok": '"%~dpn0.py" %*' in batch})

    for option, extra in [("--check", []), ("--check-full", ["--full"])]:
        with patch.object(Path, "is_file", return_value=True), patch.object(subprocess, "run") as command:
            command.return_value.returncode = 1
            completed = run([option])
        checks.append({"name": "read_only_" + option, "ok": completed == 1 and command.call_count == 1
                       and command.call_args.args[0][1:] == ["-B", "scripts/check_bank_health.py", *extra]})

    with patch.object(Path, "is_file", return_value=True), patch.object(subprocess, "run") as command:
        command.return_value.returncode = 0
        completed = run(["--repair", "--port", "8659", "--headless", "--address", "127.0.0.1"])
    calls = [call.args[0][1:] for call in command.call_args_list]
    expected = [
        ["scripts/ensure_local_dependencies.py", "requirements.txt", "--repair"],
        ["scripts/init_local_workspace.py", "--skip-gitignore-check"],
        ["scripts/migrate_schema.py", "--apply"],
        ["-m", "streamlit", "run", "question_bank_app.py", "--server.port=8659",
         "--server.headless=true", "--server.address=127.0.0.1", "--server.fileWatcherType=none"],
    ]
    checks.append({"name": "python_runs_dependencies_workspace_migration_then_server", "ok": completed == 0 and calls == expected})

    with patch.object(Path, "is_file", return_value=False), patch.dict(run.__globals__, {
        "bootstrap_python": lambda: ["bootstrap-python"],
    }), patch.object(subprocess, "run") as command:
        command.return_value.returncode = 0
        completed = run([])
    checks.append({
        "name": "first_launch_creates_venv",
        "ok": completed == 0 and command.call_args_list[0].args[0][:3] == ["bootstrap-python", "-m", "venv"],
    })

    with patch.object(Path, "is_file", return_value=True), patch.object(subprocess, "run") as command:
        command.side_effect = subprocess.CalledProcessError(7, ["dependency check"])
        completed = run([])
    checks.append({"name": "failed_preparation_stops_startup", "ok": completed == 7 and command.call_count == 1})

    passed = all(check["ok"] for check in checks)
    print(json.dumps({"status": "ok" if passed else "failed", "checks": checks}, indent=2))
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
