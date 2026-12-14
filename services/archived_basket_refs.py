"""Reviewed exceptions for archived files whose printed question numbers changed."""

import hashlib
import os


# Verified against the 2026-12-12 archive. A question number alone is not an identity.
ARCHIVED = {
    "chapters/导数/2016/2016-G-浙江卷（理）-22-导数.tex": (
        "Q006807", "14", "81fcbb66d15783cdee9d6a53536da714ed56f38172c296be4cb7a88b7a896801"),
    "chapters/数列/2018/2018-G-江苏卷-26-数列.tex": (
        "Q007374", "191", "816363630819b22a187bc468e086169ea05a4da51964e9f3392e559b8b6fd0e1"),
    "chapters/概率/2019/2019-G-江苏卷-25-概率.tex": (
        "Q007624", "222", "553c0d8c38e18b283b468e724409256a120d76fc3a039dd9c3ebc3b1c59716de"),
}


def archived_matches(conn, root, normalized, missing):
    for relative, (qid, legacy_id, digest) in ARCHIVED.items():
        key = normalized(relative)
        if key not in missing or os.path.lexists(os.path.join(root, relative)):
            continue
        row = conn.execute(
            """SELECT q.stem_tex FROM question q JOIN legacy_question_map l USING(question_id)
               WHERE q.question_id=? AND CAST(l.legacy_id AS TEXT)=?
               AND l.legacy_file_path=?""",
            (qid, legacy_id, f"sqlite_committed/{qid}.tex")).fetchone()
        if row:
            stem = (row[0] or "").strip().replace("\r\n", "\n")
            if hashlib.sha256(stem.encode()).hexdigest() == digest:
                yield key, qid
