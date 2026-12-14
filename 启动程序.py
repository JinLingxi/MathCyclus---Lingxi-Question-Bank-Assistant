"""Launch MathCyclus with the project's virtual environment."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
VENV_PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def bootstrap_python() -> list[str]:
    if os.name == "nt" and (launcher := shutil.which("py")):
        for version in ("3.12", "3.11", "3.10"):
            command = [launcher, f"-{version}"]
            probe = [*command, "-c", "import sys; sys.exit(0 if sys.maxsize > 2**32 else 1)"]
            if subprocess.run(probe, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                return command
    if sys.implementation.name == "cpython" and (3, 10) <= sys.version_info[:2] <= (3, 12) and sys.maxsize > 2**32:
        return [sys.executable]
    raise RuntimeError("请先安装 64 位 CPython 3.10、3.11 或 3.12。")


def main(argv=None, *, server_runner: Path | None = None, migration_args=("--apply",)) -> int:
    parser = argparse.ArgumentParser(description="启动 MathCyclus 高中数学题库。")
    parser.add_argument("--repair", action="store_true", help="重新安装锁定的依赖。")
    parser.add_argument("--port", type=int, default=8501, help="服务端口，默认 8501。")
    parser.add_argument("--headless", action="store_true", help="启动时不自动打开浏览器。")
    parser.add_argument("--address", help="指定服务监听地址。")
    parser.add_argument("--file-watcher", choices=("auto", "none"), default="none",
                        help="默认关闭源码监听，开发时可用 --file-watcher auto 开启。")
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--check", action="store_true", help="只读快速检查题库并退出。")
    checks.add_argument("--check-full", action="store_true", help="只读检查数据库和附件并退出。")
    args = parser.parse_args(argv)
    if args.check or args.check_full:
        if args.repair:
            parser.error("只读检查不能与 --repair 一起使用。")
        interpreter = str(VENV_PYTHON) if VENV_PYTHON.is_file() else sys.executable
        command = [interpreter, "-B", "scripts/check_bank_health.py"]
        if args.check_full:
            command.append("--full")
        return subprocess.run(command, cwd=ROOT).returncode
    if not 1 <= args.port <= 65535:
        parser.error("端口必须在 1 到 65535 之间。")

    try:
        if not VENV_PYTHON.is_file():
            print("正在创建题库虚拟环境…", flush=True)
            subprocess.run([*bootstrap_python(), "-m", "venv", str(VENV)], cwd=ROOT, check=True)

        interpreter = str(VENV_PYTHON)
        dependencies = [interpreter, "scripts/ensure_local_dependencies.py", "requirements.txt"]
        if args.repair:
            dependencies.append("--repair")

        print("正在检查题库依赖…", flush=True)
        subprocess.run(dependencies, cwd=ROOT, check=True)
        print("正在准备本地目录和数据库…", flush=True)
        subprocess.run([interpreter, "scripts/init_local_workspace.py", "--skip-gitignore-check"], cwd=ROOT, check=True)
        subprocess.run([interpreter, "scripts/migrate_schema.py", *migration_args], cwd=ROOT, check=True)

        command = [interpreter, str(server_runner)] if server_runner else [interpreter, "-m", "streamlit"]
        command.extend(("run", "question_bank_app.py", f"--server.port={args.port}",
                        f"--server.headless={'true' if args.headless else 'false'}"))
        if args.address:
            command.append(f"--server.address={args.address}")
        if args.file_watcher:
            command.append(f"--server.fileWatcherType={args.file_watcher}")
        print(f"正在启动 MathCyclus，端口 {args.port}。", flush=True)
        return subprocess.run(command, cwd=ROOT).returncode
    except subprocess.CalledProcessError as exc:
        print(f"启动准备失败，退出码 {exc.returncode}。请查看上方错误。", file=sys.stderr)
        return exc.returncode
    except (OSError, RuntimeError) as exc:
        print(f"无法启动题库。{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
