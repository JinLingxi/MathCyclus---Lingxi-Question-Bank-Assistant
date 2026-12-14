"""Install the locked Windows launcher dependencies when needed."""

from __future__ import annotations

import argparse
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def dependencies_current(requirements: Path) -> bool:
    for line in requirements.read_text(encoding="utf-8-sig").splitlines():
        requirement = line.partition("#")[0].strip()
        if not requirement:
            continue
        name, separator, expected = requirement.partition("==")
        if not separator or not name.strip() or not expected.strip():
            return False
        try:
            if version(name.strip()) != expected.strip():
                return False
        except PackageNotFoundError:
            return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("requirements", type=Path)
    parser.add_argument("--repair", action="store_true")
    args = parser.parse_args()
    if not args.repair and dependencies_current(args.requirements):
        print("Locked dependencies are already installed.", flush=True)
        return 0

    command = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check"]
    if args.repair:
        command.append("--force-reinstall")
    command.extend(("--requirement", str(args.requirements)))
    return subprocess.run(command).returncode


if __name__ == "__main__":
    raise SystemExit(main())
