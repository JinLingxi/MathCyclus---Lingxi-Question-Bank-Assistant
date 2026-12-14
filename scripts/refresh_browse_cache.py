"""Refresh optional local search and statistics caches without writing SQLite."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.short_keyword_cache import build_index
from services.statistics_service import get_statistics_from_sqlite


def main():
    if not build_index():
        raise SystemExit("短词缓存未更新，请检查正式题是否正在变更或缓存目录是否可写。")
    stats = get_statistics_from_sqlite()
    print(f"短词缓存已更新，统计覆盖 {stats['total_questions']} 道题。")


if __name__ == "__main__":
    main()
