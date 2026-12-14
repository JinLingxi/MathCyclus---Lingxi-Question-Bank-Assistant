import sqlite3

from services.exam_review_flags import exam_review_notes


def show_exam_review_notes(db_path, blocks):
    import streamlit as st

    try:
        notes = exam_review_notes(db_path, blocks)
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
        st.warning("暂时无法核对争议题清单，请在定稿前复核选题。")
        return
    for message, ids in notes.items():
        st.warning("、".join(ids) + "　" + message)
