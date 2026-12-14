"""Preview or revert only the latest recorded exam usage increment."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.exam_usage_service import review_latest_usage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--undo", metavar="DIGEST", help="撤销预览中指定的最新批次")
    args = parser.parse_args()
    result = review_latest_usage(args.db, undo_digest=args.undo)
    print("已撤销" if args.undo is not None else "仅预览，未修改引用次数")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
