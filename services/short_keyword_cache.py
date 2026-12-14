"""Exact one- and two-character Chinese searches, scoped to a tracked revision."""

from collections import defaultdict
from functools import lru_cache
import re
import logging
from threading import Lock, Thread
from time import monotonic

from services.database_service import readonly_database_connection
from services.formal_read_cache import cache_path, read_cache, write_cache
from services.statistics_service import _tracked_statistics_token, statistics_change_token


_HAN = re.compile(r"[\u4e00-\u9fff]+")
_VERSION = 1
_refresh_lock = Lock()
_retry_after = 0.0


def _segments(values):
    # LIKE on SQLite text stops at NUL. A separator prevents matches spanning
    # fields, punctuation, whitespace or unrelated entries in the same paper.
    return (part for value in values if value for part in
            _HAN.findall(str(value).partition("\0")[0]))


def build_index(db_path=None):
    from services.question_db_service import _SEARCH_FIELDS

    path = cache_path(db_path, "short_keywords")
    if path is None:
        return False
    related = defaultdict(set)
    index = {}
    with readonly_database_connection(db_path) as conn:
        conn.execute("BEGIN")
        token = _tracked_statistics_token(conn)
        if not token:
            return False
        for sql in (
            "SELECT qka.question_id,ka.name FROM question_knowledge_area qka "
            "JOIN knowledge_area ka USING(knowledge_area_id)",
            "SELECT pq.question_id,p.paper_name,p.source_name,p.track,p.paper_series,p.year,"
            "pq.question_number,pq.sub_number FROM paper_question pq JOIN paper p USING(paper_id)",
        ):
            for row in conn.execute(sql):
                related[row[0]].update(_segments(row[1:]))
        sql = f"""SELECT {', '.join(_SEARCH_FIELDS)}, qt.code, qt.name
                  FROM question q LEFT JOIN legacy_question_map l USING(question_id)
                  LEFT JOIN question_type qt ON qt.question_type_id=q.question_type_id
                  ORDER BY q.question_id"""
        for row in conn.execute(sql):
            terms = related.pop(row[0], set())
            terms.update(_segments(row))
            index[row[0]] = " ".join(terms)
    if statistics_change_token(db_path) != token:
        return False
    saved = write_cache(path, (_VERSION, token), index)
    _load.cache_clear()
    return saved


@lru_cache(maxsize=1)
def _load(path, token, mtime):
    index = read_cache(path, (_VERSION, token))
    if isinstance(index, dict) and all(isinstance(v, str) for v in index.values()):
        return index
    return None


def _refresh_stale_index(db_path):
    """One background refresh at most. Keep serving SQLite results meanwhile."""
    if not _refresh_lock.acquire(blocking=False):
        return
    if monotonic() < _retry_after:
        _refresh_lock.release()
        return

    def refresh():
        global _retry_after
        try:
            if not build_index(db_path):
                _retry_after = monotonic() + 60
        except Exception:
            _retry_after = monotonic() + 60
            logging.getLogger(__name__).exception("短词缓存刷新失败，继续使用数据库检索")
        finally:
            _refresh_lock.release()

    try:
        Thread(target=refresh, daemon=True, name="refresh-short-keywords").start()
    except RuntimeError:
        _refresh_lock.release()


def matching_ids(db_path, terms):
    if not terms or not all(len(t) <= 2 and _HAN.fullmatch(t) for t in terms):
        return None
    path = cache_path(db_path, "short_keywords")
    if path is None:
        return None
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return None
    token = statistics_change_token(db_path)
    if token[0] != "tracked":
        return None
    index = _load(path, token, stamp)
    if index is None:
        _refresh_stale_index(db_path)
        return None
    return tuple(q for q, text in index.items() if all(t in text for t in terms))
