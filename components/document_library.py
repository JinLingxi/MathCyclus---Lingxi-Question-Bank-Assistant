"""The MathCyclus library catalog and paginated PDF reader."""

from __future__ import annotations

import sys
from base64 import b64encode
from collections import defaultdict
from html import escape
from pathlib import Path

import streamlit as st
from streamlit import runtime
from streamlit.components.v1 import declare_component

from components.library_detail import render_document_notes, render_document_questions, render_reading_guide, stage_excerpt
from services.document_library_service import (
    CATEGORIES,
    SOURCE_PDF_ROOT,
    SORT_OPTIONS,
    category_counts,
    create_folder,
    document_explorer_path,
    document_path,
    find_documents,
    find_pages,
    folder_catalog,
    get_document,
    get_page_text,
    record_download,
    render_page,
    search_library_pages,
    save_document,
    show_document_in_explorer,
    textbook_edition_label,
)
from services.library_book_service import get_book_pdf_location, is_linked_textbook, list_pdf_page_questions, reference_delta
from services.library_excerpt_service import get_excerpt
from services.library_mineru_service import find_parsed_hits, parsed_page_count, text_match_boxes


PAGE_SIZE = 15
ALL_CATEGORIES = "全部资料"
VIEW_MODES = ("列表", "大图标")
SEARCH_MODES = ("资料", "正文", "公式")
DETAIL_VIEWS = ("阅读 PDF", "本资料题目", "读书笔记")
PDF_READER = declare_component("library_pdf_reader", path=str(Path(__file__).with_name("pdf_reader")))
LIBRARY_TREE_SELECTOR = (
    '[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], '
    '[data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"]'
)

LIBRARY_STYLES = """
<style>
.mc-library-masthead h2, .mc-library-list-title {
    color: var(--mc-text, #232031);
}
.mc-library-masthead h2 {
    font-family: "Noto Serif CJK SC", "Songti SC", SimSun, serif !important;
    font-size: clamp(2rem, 3.2vw, 3rem) !important;
    font-weight: 500 !important;
    line-height: 1.15;
    padding: 0;
    margin: 0;
}
.mc-library-reader-title {
    color: var(--mc-text, #232031);
    overflow-wrap: anywhere;
}
:is([data-testid="stElementContainer"], [data-testid="element-container"]):has(.mc-library-reader-split) {
    display: none;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-reader-split) > [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
    align-items: start;
    column-gap: 1.2rem;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-reader-split) > [data-testid="stHorizontalBlock"] > :is([data-testid="column"], [data-testid="stColumn"]) {
    width: 100% !important;
    min-width: 0;
}
.mc-library-guide-quote {
    color: var(--mc-text, #232031);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    line-height: 1.65;
    border-top: 1px solid var(--mc-border, #d9cfea);
    padding-top: .6rem;
}
.mc-library-abstract {
    border-top: 1px solid var(--mc-border, #d9cfea);
    padding-top: .75rem;
    overflow-wrap: anywhere;
}
.mc-library-abstract p { line-height: 1.75; margin: 0 0 .8rem; }
.mc-library-abstract p:last-child { margin-bottom: 0; }
.mc-library-abstract strong { color: var(--mc-accent-strong, #6337a4); font-weight: 680; }
.mc-library-page-text {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    line-height: 1.65;
}
.mc-library-search-title {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: .4rem .75rem;
    border-top: 1px solid var(--mc-border, #d9cfea);
    padding-top: .65rem;
    overflow-wrap: anywhere;
}
.mc-library-search-title span { color: var(--mc-muted, #60566e); font-size: .82rem; }
.mc-library-page-hit { overflow-wrap: anywhere; }
.mc-library-page-hit b { color: #583781; font-size: .84rem; }
.mc-library-page-hit p { margin: .2rem 0 0; }
@media (max-width: 900px) {
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-reader-split) > [data-testid="stHorizontalBlock"] {
        grid-template-columns: minmax(0, 1fr);
        row-gap: 1rem;
    }
}
iframe[title$=".library_pdf_reader"] {
    scroll-margin-top: 3rem;
}
:is([data-testid="stElementContainer"], [data-testid="element-container"]):has(.mc-library-reader-actions) {
    display: none;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-reader-actions) > [data-testid="stHorizontalBlock"] {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.65fr);
    gap: .5rem;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-reader-actions) > [data-testid="stHorizontalBlock"] > :is([data-testid="column"], [data-testid="stColumn"]) {
    width: auto !important;
    min-width: 0;
}
.mc-library-meta {
    color: var(--mc-muted, #60566e);
    font-size: .86rem;
    margin: .22rem 0 0;
    overflow-wrap: anywhere;
}

:is([data-testid="stElementContainer"], [data-testid="element-container"]):has(.mc-library-categories) {
    display: none;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] {
    flex-direction: column;
    gap: 0;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] > label {
    --mc-tree-step: 1.125rem;
    --mc-tree-indent: min(calc(var(--mc-tree-depth, 0) * var(--mc-tree-step)), 42%);
    position: relative;
    border-radius: .4rem;
    padding: .4rem .55rem .4rem calc(1.7rem + var(--mc-tree-indent));
    margin: var(--mc-tree-row-gap, .2rem) 0 0;
    min-height: var(--mc-tree-row-height, 2.5rem);
    width: 100%;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] > label::before {
    content: "";
    position: absolute;
    top: 50%;
    left: calc(.75rem + var(--mc-tree-indent));
    width: .4rem;
    height: .4rem;
    border-right: 1.5px solid currentColor;
    border-bottom: 1.5px solid currentColor;
    opacity: var(--mc-tree-chevron-visible, 0);
    transform: translateY(-65%) rotate(var(--mc-tree-chevron-angle, -45deg));
    pointer-events: none;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] > label::after {
    content: "";
    position: absolute;
    inset: 0 auto 0 .9rem;
    width: var(--mc-tree-indent);
    background: repeating-linear-gradient(
        to right, var(--mc-border, #d9cfea) 0 1px, transparent 1px var(--mc-tree-step)
    );
    pointer-events: none;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] > label > div:last-child {
    min-width: 0;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] > label p {
    overflow-wrap: anywhere;
    line-height: 1.35;
    font-size: var(--mc-tree-font-size, 1rem);
    font-weight: var(--mc-tree-font-weight, 650);
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] > label > div:first-child {
    position: absolute;
    opacity: 0;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] > label:hover {
    background: color-mix(in srgb, var(--mc-accent-soft, #ede5fa) 55%, transparent);
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] > label:has(input:checked) {
    background: var(--mc-accent-soft, #ede5fa);
    color: #4b2683;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] > label:has(input:checked) p {
    font-weight: 650;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-categories) [role="radiogroup"] > label:has(input:focus-visible) {
    outline: 2px solid var(--mc-accent, #5b21b6);
    outline-offset: -2px;
}
.mc-library-filter-title {
    color: var(--mc-muted, #60566e);
    font-size: .82rem;
    font-weight: 650;
    margin: 0;
}
.mc-library-list-title {
    font-size: 1.35rem;
    font-weight: 650;
    line-height: 1.25;
    margin: 0;
    padding: 0;
}
.mc-library-list-count {
    color: var(--mc-muted, #60566e);
    font-size: .82rem;
    margin: .2rem 0 0;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-table-head) {
    --mc-library-action-width: 5rem;
    background: #fcfaff;
    border: 1px solid var(--mc-border, #d9cfea);
    border-radius: .65rem;
    gap: 0;
    overflow: hidden;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-table-head):has(.mc-library-catalog-actions) {
    --mc-library-action-width: 9rem;
}
.mc-library-table-head, .mc-library-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(4.1rem, .24fr) minmax(3.6rem, .26fr) minmax(2.8rem, .16fr) minmax(3.2rem, .18fr);
    align-items: center;
    column-gap: .75rem;
    padding: .8rem 1rem;
    min-width: 0;
}
.mc-library-table-head {
    background: #f4eff9;
    color: var(--mc-muted, #60566e);
    font-size: .8rem;
    font-weight: 650;
    padding-right: calc(var(--mc-library-action-width) + 1rem);
}
[data-testid="stHorizontalBlock"]:has(.mc-library-row):not(:has(.mc-library-table-head)) {
    display: grid !important;
    grid-template-columns: minmax(0, 1fr) var(--mc-library-action-width, 5rem);
    column-gap: 0 !important;
    border-top: 1px solid var(--mc-border, #d9cfea);
    align-items: center;
}
[data-testid="stHorizontalBlock"]:has(.mc-library-row):not(:has(.mc-library-table-head)):hover {
    background: #f8f3fd;
}
[data-testid="stHorizontalBlock"]:has(.mc-library-row):not(:has(.mc-library-table-head)) > :is([data-testid="column"], [data-testid="stColumn"]) {
    width: auto !important;
    min-width: 0;
}
[data-testid="stMarkdownContainer"]:has(> :is(.mc-library-table-head, .mc-library-row)) {
    margin-bottom: 0 !important;
}
[data-testid="stHorizontalBlock"]:has(.mc-library-row):not(:has(.mc-library-table-head)) [data-testid="stButton"] {
    box-sizing: border-box;
    width: 100% !important;
    padding-right: .9rem;
}
[data-testid="stHorizontalBlock"]:has(.mc-library-row):not(:has(.mc-library-table-head)) [data-testid="stButton"] button {
    width: 100% !important;
    min-height: 2rem;
    padding: .25rem .45rem;
    align-items: center !important;
    justify-content: center !important;
    border: 1px solid var(--mc-border, #d9cfea);
    border-radius: 2rem;
    background: #fcfaff;
    color: #59338a;
}
[data-testid="stHorizontalBlock"]:has(.mc-library-row):not(:has(.mc-library-table-head)) [data-testid="stButton"] button :is([data-testid="stMarkdownContainer"], p) {
    margin: 0 !important;
    line-height: 1.25;
}
[data-testid="stHorizontalBlock"]:has(.mc-library-row):not(:has(.mc-library-table-head)) [data-testid="stButton"] button:hover {
    background: var(--mc-accent-soft, #ede5fa);
}
:is([data-testid="stElementContainer"], [data-testid="element-container"]):has(.mc-library-catalog-actions) {
    display: none;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-catalog-actions) {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: .25rem;
    padding-right: .5rem;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-catalog-actions) :is([data-testid="stButton"], [data-testid="stElementContainer"], [data-testid="element-container"]) {
    width: 100% !important;
    min-width: 0;
    padding-right: 0 !important;
}
.mc-library-detail-question { overflow-wrap: anywhere; }
.mc-library-detail-question .mc-library-meta { margin: .25rem 0 0; }
.mc-library-note-excerpt {
    margin: 0;
    padding: .35rem .85rem;
    border-inline-start: 1px solid var(--mc-border, #d9cfea);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    line-height: 1.7;
}
body:has(.mc-library-questions-split) .block-container {
    width: 100% !important;
    max-width: none !important;
    padding-inline: clamp(.7rem, 1.5vw, 2.15rem) !important;
}
:is([data-testid="stElementContainer"], [data-testid="element-container"]):has(:is(.mc-library-questions-split, .mc-library-questions-grid)) {
    display: none;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-questions-split) > [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: clamp(215px, 19%, 300px) minmax(0, 1fr);
    align-items: start;
    gap: 1.25rem;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-questions-split) > [data-testid="stHorizontalBlock"] > :is([data-testid="column"], [data-testid="stColumn"]) {
    width: 100% !important;
    min-width: 0;
}
:is([data-testid="column"], [data-testid="stColumn"]):has(.mc-library-questions-grid):not(:has(:is([data-testid="column"], [data-testid="stColumn"]) .mc-library-questions-grid)) {
    container: library-question-results / inline-size;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-questions-grid) {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1rem;
    align-items: start;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-questions-grid) > * {
    min-width: 0;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-questions-grid)
    :is(.mc-preview-figure, .mc-preview-image-thumb, .mc-preview-figure img) {
    max-width: 100%;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-questions-grid)
    .katex-display {
    max-width: 100%;
    overflow-x: auto;
}
@container library-question-results (max-width: 799px) {
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-questions-grid) {
        grid-template-columns: minmax(0, 1fr);
    }
}
@media (max-width: 900px) {
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="stElementContainer"], [data-testid="element-container"]) .mc-library-questions-split) > [data-testid="stHorizontalBlock"] {
        grid-template-columns: minmax(0, 1fr);
    }
}
.mc-library-book {
    min-width: 0;
    display: flex;
    align-items: center;
    gap: .8rem;
}
.mc-library-cover {
    display: grid;
    place-items: center;
    box-sizing: border-box;
    flex: 0 0 2.6rem;
    width: 2.6rem;
    height: 3.55rem;
    object-fit: cover;
    border: 1px solid #e2d8ef;
    border-radius: .23rem;
    background: #f0e8f9;
    color: #5a4181;
    font-size: .68rem;
    font-weight: 650;
}
.mc-library-row h3 {
    color: var(--mc-text, #232031);
    font-size: .98rem;
    font-weight: 650;
    line-height: 1.38;
    margin: 0;
    padding: 0;
    overflow-wrap: anywhere;
}
.mc-library-row p, .mc-library-field {
    color: var(--mc-muted, #60566e);
    font-size: .82rem;
    margin: .22rem 0 0;
    font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
}
.mc-library-field { margin: 0; }
.mc-library-question-edition {
    display: inline-block;
    padding: .08rem .48rem;
    margin: .16rem .45rem 0 0;
    background: #eee9ff;
    color: #5632a9;
    font: 650 .8rem/1.55 "Microsoft YaHei", sans-serif;
    border-radius: .38rem;
}
.mc-library-row .mc-library-detail-value, .mc-library-row .mc-library-compact-meta,
.mc-library-tile .mc-library-detail-value {
    font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif;
    font-size: .9rem;
    font-weight: 700;
    color: var(--mc-text, #232031);
    font-variant-numeric: tabular-nums;
}
.mc-library-edition-heading {
    display: flex;
    align-items: center;
    gap: .7rem;
    font-weight: 700;
    padding: .6rem 1rem;
    color: var(--mc-text, #232031);
    background: #f4eff9;
}
.mc-library-edition-heading::after {
    content: "";
    flex: 1;
    border-top: 1px solid var(--mc-border, #d9cfea);
}
.mc-library-row .mc-library-kind { color: #63408f; font-weight: 600; }
.mc-library-compact-meta { display: none; }
.mc-library-empty {
    color: var(--mc-muted, #60566e);
    border-top: 1px solid var(--mc-border, #d9cfea);
    padding: 2rem 1rem;
    font-size: .9rem;
}
[data-testid="stHorizontalBlock"]:has(.mc-library-masthead):has(> :nth-child(3)) {
    display: grid !important;
    grid-template-columns: minmax(0, 1fr) 8.75rem 6.75rem;
    gap: .65rem !important;
    align-items: center;
}
[data-testid="stHorizontalBlock"]:has(.mc-library-masthead) > :is([data-testid="column"],[data-testid="stColumn"]) {
    width: 100% !important;
    min-width: 0 !important;
}
@media (max-width: 640px) {
    [data-testid="stHorizontalBlock"]:has(.mc-library-masthead):has(> :nth-child(3)) {
        grid-template-columns: 1.3fr 1fr;
    }
    [data-testid="stHorizontalBlock"]:has(.mc-library-masthead) > :first-child { grid-column: 1 / -1; }
}
[data-testid="stHorizontalBlock"]:has(.mc-library-masthead) [data-testid="stButton"] {
    display: flex;
    justify-content: flex-end;
}
:is([data-testid="stElementContainer"], [data-testid="element-container"]):has(:is(.mc-library-view-anchor, .mc-library-sort-anchor, .mc-library-grid-anchor)) {
    display: none;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-sort-anchor) [data-baseweb="select"] > div {
    border-radius: 2rem !important;
    background: #efe7f8 !important;
    border-color: #d9c9e8 !important;
    min-height: 2.25rem;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-sort-anchor) [data-baseweb="select"] > div::before {
    content: "排序";
    padding-left: .75rem;
    color: #5a4181;
    font-size: .8rem;
    white-space: nowrap;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-view-anchor) [role="radiogroup"] {
    gap: .15rem;
    flex-wrap: nowrap;
    padding: .15rem;
    border: 1px solid #decee9;
    border-radius: 2rem;
    width: fit-content;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-view-anchor) [role="radiogroup"] > label {
    margin: 0;
    padding: .33rem .62rem;
    border-radius: 2rem;
    white-space: nowrap;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-view-anchor) [role="radiogroup"] > label > div:first-child {
    position: absolute;
    opacity: 0;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-view-anchor) [role="radiogroup"] > label:has(input:checked) {
    background: var(--mc-accent-soft, #ede5fa);
    color: #4b2683;
    font-weight: 650;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-view-anchor) [role="radiogroup"] > label:has(input:focus-visible) {
    outline: 2px solid var(--mc-accent, #5b21b6);
    outline-offset: -2px;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-grid-anchor) {
    display: grid !important;
    grid-template-columns: repeat(auto-fill, minmax(min(8.5rem, 100%), 1fr));
    gap: 1.6rem .8rem;
    align-items: stretch;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-tile) {
    box-sizing: border-box;
    border: 1px solid var(--mc-border, #d9cfea);
    border-radius: .6rem;
    background: #fcfaff;
    padding: .65rem;
    gap: .38rem;
    height: 100%;
    min-width: 0;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-tile) > :is([data-testid="element-container"], [data-testid="stElementContainer"]) {
    width: 100% !important;
    min-width: 0;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-tile) :is([data-testid="stMarkdown"], [data-testid="stMarkdownContainer"], [data-testid="stButton"], [data-testid="stButton"] button) {
    width: 100% !important;
    max-width: 100% !important;
    min-width: 0;
}
[data-testid="stMarkdownContainer"]:has(.mc-library-tile) {
    margin-bottom: 0 !important;
}
.mc-library-tile {
    min-width: 0;
    text-align: center;
}
.mc-library-tile-cover {
    display: grid;
    place-items: center;
    height: 9rem;
    margin-bottom: .6rem;
    overflow: hidden;
    border-radius: .4rem;
    background: #f2ecf9;
}
.mc-library-tile-cover .mc-library-cover {
    width: auto;
    height: 7.8rem;
    max-width: 85%;
    object-fit: contain;
    flex: none;
    background: #faf7fd;
}
.mc-library-tile-cover span.mc-library-cover {
    width: 5.4rem;
}
.mc-library-tile h3 {
    color: var(--mc-text, #232031);
    font-size: .9rem;
    font-weight: 650;
    line-height: 1.4;
    min-height: 2.52rem;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    overflow-wrap: anywhere;
    padding: 0;
    margin: 0;
}
.mc-library-tile p {
    color: var(--mc-muted, #60566e);
    font-size: .76rem;
    margin: .22rem 0 0;
}
[data-testid="stCode"] pre { white-space: pre-wrap; overflow-wrap: anywhere; }
@media (max-width: 1000px) {
    .mc-library-table-head, .mc-library-row { grid-template-columns: minmax(0, 1fr) minmax(3rem, .15fr); }
    .mc-library-extra { display: none; }
    .mc-library-row .mc-library-compact-meta { display: block; }
}
@media (max-width: 640px) {
    [data-testid="stHorizontalBlock"]:has(.mc-library-categories) {
        row-gap: 1rem;
    }
    .mc-library-table-head, .mc-library-row { padding-left: .65rem; column-gap: .35rem; }
    .mc-library-book { gap: .55rem; }
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-table-head) { --mc-library-action-width: 3.85rem; }
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"], [data-testid="stElementContainer"]) .mc-library-table-head):has(.mc-library-catalog-actions) { --mc-library-action-width: 6.5rem; }
    [data-testid="stHorizontalBlock"]:has(.mc-library-row):not(:has(.mc-library-table-head)) [data-testid="stButton"] { padding-right: .4rem; }
    [data-testid="stHorizontalBlock"]:has(.mc-library-masthead) [data-testid="stButton"] { justify-content: flex-start; }
}
</style>
"""


def _document_details(document):
    metadata = [
        document["author"], document["publisher"], document["publication_year"],
        document["edition"], document["keywords"],
    ]
    return " · ".join(escape(str(value)) for value in metadata if value)


def _open_document(document_id, keyword="", view=DETAIL_VIEWS[0]):
    st.session_state["library_document_id"] = document_id
    st.session_state["library_reader_initial_query"] = keyword
    st.session_state["library_document_view"] = view


def _set_library_state(key, value):
    st.session_state[key] = value


@st.dialog("新建文件夹")
def _new_folder(db_path, current_category, current_path):
    with st.form("library_new_folder_form"):
        category = st.selectbox(
            "资料分类", CATEGORIES, index=CATEGORIES.index(current_category) if current_category in CATEGORIES else 0,
        )
        path = st.text_input(
            "文件夹路径", value=f"{current_path}/" if current_path else "",
            placeholder="例如 教育部教育考试院/题库构建",
        )
        submitted = st.form_submit_button("新建文件夹", type="primary")
    if submitted:
        try:
            path = create_folder(db_path, category, path)
        except ValueError as exc:
            st.error(str(exc))
            return
        st.session_state["library_location"] = (category, path)
        st.session_state["library_notice"] = "文件夹已就绪。"
        st.rerun()


@st.dialog("上传资料", width="large")
def _upload_document(db_path, root):
    current_category, current_path = st.session_state.get("library_location", (ALL_CATEGORIES, ""))
    with st.form("library_upload_form"):
        uploaded = st.file_uploader("PDF 文件", type=["pdf"], accept_multiple_files=False)
        title = st.text_input("资料标题", placeholder="留空时使用文件名")
        category_col, author_col = st.columns(2)
        category = category_col.selectbox(
            "资料分类", CATEGORIES, index=CATEGORIES.index(current_category) if current_category in CATEGORIES else 0,
        )
        author = author_col.text_input("作者或编者")
        folder_path = st.text_input("文件夹路径", value=current_path, placeholder="留空时放在分类下，层级用 / 分隔")
        publisher_col, year_col, edition_col = st.columns([2, 1, 1])
        publisher = publisher_col.text_input("出版社或机构")
        year = year_col.text_input("出版年份", placeholder="如 2026")
        edition = edition_col.text_input("版次")
        keywords = st.text_input("关键词", placeholder="例如 人教 A 版、必修第一册")
        submitted = st.form_submit_button("保存到图书馆", type="primary")
    if not submitted:
        return
    if uploaded is None:
        st.error("请先选择 PDF 文件。")
        return
    if year.strip() and (not year.strip().isascii() or not year.strip().isdecimal() or len(year.strip()) > 4):
        st.error("请用数字填写出版年份，例如 2026。")
        return
    try:
        with st.spinner("正在保存 PDF 并读取文字层…"):
            uploaded.seek(0)
            document_id, created = save_document(
                db_path, uploaded, uploaded.name, title=title, category=category, author=author,
                publisher=publisher, edition=edition, publication_year=int(year) if year.strip() else None,
                keywords=keywords, folder_path=folder_path, root=root,
            )
    except (ValueError, OSError) as exc:
        st.error(str(exc))
        return

    _open_document(document_id)
    st.session_state["library_notice"] = "资料已保存。" if created else "这份 PDF 已收录，已打开原条目。"
    st.rerun()


@st.cache_data(show_spinner=False, max_entries=180)
def _cover_image(path, mtime_ns, max_dimension):
    return b64encode(render_page(path, 1, max_dimension=max_dimension, image_format="jpeg")).decode("ascii")


def _cover_markup(document, root, max_dimension):
    path = document_path(document, root)
    try:
        cover = _cover_image(path, path.stat().st_mtime_ns, max_dimension)
    except (OSError, RuntimeError, ValueError):
        return '<span class="mc-library-cover" aria-hidden="true">PDF</span>'
    return f'<img class="mc-library-cover" src="data:image/jpeg;base64,{cover}" alt="">'


def _question_badge(document):
    label = document.get("question_edition")
    if not label:
        return ""
    return f'<span class="mc-library-question-edition">题目 · {escape(label)}</span>'


def _catalog_row(document, root):
    author = " · ".join(escape(value) for value in (document["author"], document["publisher"]) if value)
    year = str(document["publication_year"] or "")
    edition = escape(document["edition"])
    pages = f'{document["page_count"]} 页'
    category = escape(document["category"])
    compact = " · ".join(value for value in (year, edition, pages) if value)
    return (
        '<article class="mc-library-row">'
        f'<div class="mc-library-book">{_cover_markup(document, root, 136)}<div>'
        f'<h3>{escape(document["title"])}</h3>'
        f'<p>{_question_badge(document)}{author}</p>'
        f'<p class="mc-library-compact-meta">{compact}</p></div></div>'
        f'<span class="mc-library-field mc-library-extra">{year or "—"}</span>'
        f'<span class="mc-library-field mc-library-extra mc-library-detail-value">{edition or "—"}</span>'
        f'<span class="mc-library-field mc-library-extra mc-library-detail-value">{pages}</span>'
        f'<span class="mc-library-field mc-library-kind">{category}</span></article>'
    )


def _catalog_tile(document, root):
    title = escape(document["title"])
    category = escape(document["category"])
    year = document["publication_year"]
    metadata = " · ".join(value for value in (category, f"{year} 年" if year else "") if value)
    details = " · ".join(value for value in (escape(document["edition"]), f'{document["page_count"]} 页') if value)
    return (
        f'<article class="mc-library-tile" title="{title}">'
        f'<div class="mc-library-tile-cover">{_cover_markup(document, root, 320)}</div>'
        f'<h3>{title}</h3><p>{_question_badge(document)}{metadata}</p><p class="mc-library-detail-value">{details}</p></article>'
    )


def _open_button(document, reader_keyword):
    document_id = document["document_id"]
    has_questions_view = document["category"] in {"教材", "教辅"}
    with st.container():
        if has_questions_view:
            st.markdown('<span class="mc-library-catalog-actions" aria-hidden="true"></span>', unsafe_allow_html=True)
        st.button("打开", key=f"library_open_{document_id}", use_container_width=True,
                  on_click=_open_document, args=(document_id, reader_keyword))
        if has_questions_view:
            st.button("题目", key=f"library_questions_{document_id}", use_container_width=True,
                      on_click=_open_document, args=(document_id, "", DETAIL_VIEWS[1]))


def _render_library_tree(db_path, categories):
    counts, editions = folder_catalog(db_path, show_question_editions=True)
    children = defaultdict(list)
    for category, path in sorted(counts, key=lambda node: node[1].casefold()):
        children[category, path.rpartition("/")[0]].append(path)

    active = st.session_state.get("library_location", (ALL_CATEGORIES, ""))
    if active[1] and active not in counts:
        active = (active[0], "")
    options = [(ALL_CATEGORIES, "")]
    labels = {options[0]: f"全部资料 · {sum(categories.values())}"}
    row_styles = []

    def add_node(category, path, depth):
        node = category, path
        name = path.rsplit("/", 1)[-1] if path else category
        if category == "教材" and path:
            years = editions.get(path, set())
            if len(years) == 1:
                year = next(iter(years))
                if year and year[:4] not in name:
                    name += f"（{year}）"
            elif years:
                name += "（多版）"
        count = counts[node] if path else categories.get(category, 0)
        expanded = category == active[0] and (
            not path or active[1] == path or active[1].startswith(path + "/")
        )
        branch = children[node]
        labels[node] = f"{name} · {count}"
        options.append(node)
        style = []
        if depth:
            style.extend((
                f"--mc-tree-depth: {depth}", "--mc-tree-font-size: .9rem",
                "--mc-tree-font-weight: 450", "--mc-tree-row-gap: 0", "--mc-tree-row-height: 2.25rem",
            ))
        if branch:
            style.append("--mc-tree-chevron-visible: .75")
            if expanded:
                style.append("--mc-tree-chevron-angle: 45deg")
        if style:
            row_styles.append(f"{LIBRARY_TREE_SELECTOR} > label:nth-child({len(options)}) {{ {'; '.join(style)} }}")
        if expanded:
            for child in branch:
                add_node(category, child, depth + 1)

    for category in CATEGORIES:
        add_node(category, "", 0)

    st.markdown('<p class="mc-library-filter-title">资料分类</p>', unsafe_allow_html=True)
    with st.container():
        # Radio labels parse Markdown and discard leading whitespace. Apply depth to the rows themselves.
        st.markdown(
            '<span class="mc-library-categories" aria-hidden="true"></span>'
            f'<style>{"".join(row_styles)}</style>', unsafe_allow_html=True,
        )
        st.radio(
            "按资料分类和文件夹筛选", options, index=options.index(active),
            key="library_folder_tree", label_visibility="collapsed", format_func=labels.__getitem__,
            on_change=lambda: _set_library_state("library_location", st.session_state["library_folder_tree"]),
        )
    if st.button("＋ 新建文件夹", key="library_create_folder", use_container_width=True):
        _new_folder(db_path, *active)
    return active


def _catalog_page_controls(count, page):
    if count <= PAGE_SIZE:
        return
    previous, indicator, following = st.columns([1, 1, 1])
    previous.button(
        "上一页", key="library_catalog_previous", disabled=page == 0,
        on_click=_set_library_state, args=("library_catalog_page", page - 1),
        use_container_width=True,
    )
    indicator.caption(f"第 {page + 1} / {(count + PAGE_SIZE - 1) // PAGE_SIZE} 页")
    following.button(
        "下一页", key="library_catalog_next", disabled=(page + 1) * PAGE_SIZE >= count,
        on_click=_set_library_state, args=("library_catalog_page", page + 1),
        use_container_width=True,
    )


def _open_catalog_match(match, keyword, formulas):
    _open_document(match["document_id"])
    st.session_state["library_catalog_match"] = (match, keyword, formulas)


def _render_catalog_matches(db_path, keyword, category, folder_path, formulas, page):
    rows, total = search_library_pages(db_path, keyword, category=category, folder_path=folder_path,
                                       formulas=formulas, limit=PAGE_SIZE, offset=page * PAGE_SIZE)
    st.markdown(f"### {'公式命中' if formulas else '正文命中'}")
    if not rows:
        st.info("没有找到匹配页。可以修改关键词或选择其他分类。")
        return
    st.caption(f"共 {total} 个命中页")
    previous_document = None
    for row in rows:
        if row["document_id"] != previous_document:
            st.markdown(
                f'<div class="mc-library-search-title"><strong>{escape(row["title"])}</strong>'
                f'<span>{escape(row["category"])}</span></div>', unsafe_allow_html=True,
            )
            previous_document = row["document_id"]
        result, action = st.columns([5.2, 1], gap="small", vertical_alignment="center")
        result.markdown(
            f'<div class="mc-library-page-hit"><b>PDF 第 {row["page_number"]} 页</b>'
            f'<p>{escape(row["excerpt"])}</p></div>', unsafe_allow_html=True,
        )
        action.button(
            "跳到原页", key=f'library_hit_{row["document_id"]}_{row["page_number"]}',
            on_click=_open_catalog_match, args=(row, keyword, formulas), use_container_width=True,
        )
    _catalog_page_controls(total, page)


def _edition_groups(documents):
    groups = defaultdict(list)
    for document in documents:
        label = textbook_edition_label(document["edition"])
        version = document.get("question_edition")
        if version:
            label = version + "题目"
            if "印刷" in document["edition"]:
                label += " · " + document["edition"][:4] + "年印本"
        groups[label].append(document)
    return {label: groups[label] for label in sorted(groups, reverse=True)}


def _edition_heading(label, count):
    st.markdown(
        f'<div class="mc-library-edition-heading">{escape(label or "版次年份未标注")} · {count} 份</div>',
        unsafe_allow_html=True,
    )


def _render_catalog(db_path, root):
    categories = category_counts(db_path)
    saved_filters = st.session_state.get("library_catalog_filters", ((ALL_CATEGORIES, ""), "", SEARCH_MODES[0], "最近上传"))
    if isinstance(saved_filters[0], str):
        saved_filters = ((saved_filters[0], ""), *saved_filters[1:])
    if isinstance(saved_filters[2], bool):
        saved_filters = (saved_filters[0], saved_filters[1], "正文" if saved_filters[2] else "资料", saved_filters[3])
    if "library_location" not in st.session_state:
        st.session_state["library_location"] = saved_filters[0]
    keys = ("library_keyword", "library_search_mode", "library_sort")
    for key, value in zip(keys, saved_filters[1:]):
        if key not in st.session_state:
            st.session_state[key] = value

    search_col, text_col = st.columns([2.1, 2.7], vertical_alignment="center")
    with text_col:
        st.markdown('<span class="mc-library-view-anchor" aria-hidden="true"></span>', unsafe_allow_html=True)
        search_mode = st.radio("全馆搜索类型", SEARCH_MODES, horizontal=True, key=keys[1], label_visibility="collapsed")
    placeholder = {
        "资料": "搜索标题、作者、出版社或关键词",
        "正文": "搜索全馆 PDF 正文",
        "公式": "输入公式的 LaTeX",
    }[search_mode]
    keyword = search_col.text_input(
        "搜索资料", placeholder=placeholder, key=keys[0], label_visibility="collapsed",
    )

    filters, catalog = st.columns([.95, 4.1], gap="large")
    with filters:
        category, folder_path = _render_library_tree(db_path, categories)

    with catalog:
        category_filter = "" if category == ALL_CATEGORIES else category
        if search_mode != "资料" and keyword.strip():
            current_filters = ((category, folder_path), keyword, search_mode, saved_filters[3])
            if current_filters != saved_filters:
                st.session_state["library_catalog_filters"] = current_filters
                st.session_state["library_catalog_page"] = 0
            _render_catalog_matches(db_path, keyword.strip(), category_filter, folder_path,
                                    search_mode == "公式", st.session_state.get("library_catalog_page", 0))
            return
        heading_col, view_col, sort_col = st.columns([2.5, 1, 1.45], vertical_alignment="center")
        if "library_view_choice" not in st.session_state:
            st.session_state["library_view_choice"] = st.session_state.get("library_saved_view", VIEW_MODES[0])
        with view_col:
            st.markdown('<span class="mc-library-view-anchor" aria-hidden="true"></span>', unsafe_allow_html=True)
            view = st.radio(
                "显示方式", VIEW_MODES, key="library_view_choice", horizontal=True, label_visibility="collapsed",
            )
        st.session_state["library_saved_view"] = view
        with sort_col:
            st.markdown('<span class="mc-library-sort-anchor" aria-hidden="true"></span>', unsafe_allow_html=True)
            sorting = st.selectbox(
                "排序", list(SORT_OPTIONS), key=keys[2], label_visibility="collapsed",
            )
        group_editions = category == "教材" and bool(folder_path)
        groups = {}
        selected = None
        if group_editions:
            # Group all matching metadata before pagination so each edition stays together.
            documents, count = find_documents(
                db_path, category=category, keyword=keyword, folder_path=folder_path, sort=sorting, limit=-1,
            )
            groups = _edition_groups(documents)
            if len(groups) > 1:
                options = [None, *groups]
                saved_edition = saved_filters[4] if len(saved_filters) > 4 and saved_filters[0] == (category, folder_path) else None
                edition_key = f"library_edition_{folder_path}"
                if edition_key not in st.session_state and saved_edition in groups:
                    st.session_state[edition_key] = saved_edition
                selected = st.radio(
                    "按版次年份筛选", options, horizontal=True, label_visibility="collapsed",
                    format_func=lambda label: "全部版次" if label is None else label or "版次年份未标注",
                    key=edition_key,
                )
                if selected is not None:
                    groups = {selected: groups[selected]}
                documents = [doc for group in groups.values() for doc in group]
                count = len(documents)
        current_filters = ((category, folder_path), keyword, search_mode, sorting, selected)
        if current_filters != saved_filters:
            st.session_state["library_catalog_filters"] = current_filters
            st.session_state["library_catalog_page"] = 0
        page = st.session_state.get("library_catalog_page", 0)
        if group_editions:
            page = min(page, max(0, (count - 1) // PAGE_SIZE))
            st.session_state["library_catalog_page"] = page
            documents = documents[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
        else:
            documents, count = find_documents(
                db_path, category=category_filter, keyword=keyword,
                folder_path=folder_path, sort=sorting, limit=PAGE_SIZE, offset=page * PAGE_SIZE,
            )
        show_groups = len(groups) > 1 or any("题目" in label for label in groups)
        page_groups = _edition_groups(documents) if show_groups else {"": documents}
        parent, _, folder_name = folder_path.rpartition("/")
        breadcrumb = " / ".join((category, *parent.split("/"))) if parent else category
        location = f'<p class="mc-library-meta">{escape(breadcrumb)}</p>' if folder_path else ""
        heading_col.markdown(
            f'{location}<h3 class="mc-library-list-title">{escape(folder_name or category)}</h3>'
            f'<p class="mc-library-list-count">共 {count} 份资料</p>', unsafe_allow_html=True,
        )
        empty = "上传 PDF 后，资料会出现在目录中。" if not categories else "没有匹配的资料。可以切换分类或修改关键词。"
        if view == VIEW_MODES[0]:
            with st.container():
                st.markdown(
                    '<div class="mc-library-table-head" aria-hidden="true">'
                    '<span>资料名称</span><span class="mc-library-extra">出版年份</span>'
                    '<span class="mc-library-extra">版次</span><span class="mc-library-extra">页数</span>'
                    '<span>分类</span></div>',
                    unsafe_allow_html=True,
                )
                if not documents:
                    st.markdown(f'<div class="mc-library-empty">{empty}</div>', unsafe_allow_html=True)
                for label, group in page_groups.items():
                    if show_groups:
                        _edition_heading(label, len(groups[label]))
                    for document in group:
                        details, action = st.columns([5, 1], vertical_alignment="center")
                        details.markdown(_catalog_row(document, root), unsafe_allow_html=True)
                        with action:
                            _open_button(document, "")
        elif documents:
            for label, group in page_groups.items():
                if show_groups:
                    _edition_heading(label, len(groups[label]))
                with st.container():
                    st.markdown('<span class="mc-library-grid-anchor" aria-hidden="true"></span>', unsafe_allow_html=True)
                    for document in group:
                        with st.container():
                            st.markdown(_catalog_tile(document, root), unsafe_allow_html=True)
                            _open_button(document, "")
        else:
            st.markdown(f'<div class="mc-library-empty">{empty}</div>', unsafe_allow_html=True)

        _catalog_page_controls(count, page)


def _set_pdf_jump(key, page, boxes, text, *, can_excerpt=False):
    serial = st.session_state.get(key, {}).get("serial", 0) + 1
    st.session_state[key] = {
        "page": page, "boxes": boxes, "serial": serial, "text": text, "can_excerpt": can_excerpt,
    }


def open_book_pdf_source(db_path, link_id):
    location = get_book_pdf_location(db_path, link_id)
    if not location:
        return False
    document_id = location["document_id"]
    _open_document(document_id)
    _set_pdf_jump(f"library_pdf_match_{document_id}", location["page"], location["boxes"], location["question_id"])
    return True


def open_library_excerpt(db_path, excerpt_id):
    excerpt = get_excerpt(db_path, excerpt_id)
    if not excerpt:
        return False
    document_id = excerpt["document_id"]
    _open_document(document_id)
    _set_pdf_jump(f"library_pdf_match_{document_id}", excerpt["page_number"], excerpt["boxes"], excerpt["content"])
    return True


def _jump_to_pdf_match(key, match, keyword, pdf, formulas):
    page = match["page_number"]
    boxes = [] if formulas else text_match_boxes(pdf, page, keyword)
    if not boxes and match.get("box"):
        boxes = [match["box"]]
    _set_pdf_jump(key, page, boxes, match["excerpt"], can_excerpt=True)


def _find_pdf_matches(db_path, document, keyword, formulas, parsed, request_id):
    document_id = document["document_id"]
    matches = find_parsed_hits(db_path, document_id, keyword, formulas=formulas) if parsed else []
    if not formulas and document["has_text"]:
        parsed_pages = {match["page_number"] for match in matches}
        matches.extend(match for match in find_pages(db_path, document_id, keyword)
                       if match["page_number"] not in parsed_pages)
        matches.sort(key=lambda match: match["page_number"])
    return {
        "id": request_id, "keyword": keyword, "formulas": formulas,
        "matches": matches[:20], "truncated": len(matches) > 20,
    }


def _handle_reader_action(db_path, document, pdf, parsed, reader_key, search_key, jump_key):
    action = st.session_state.get(reader_key)
    if not isinstance(action, dict):
        return
    request_id = action.get("id")
    kind = action.get("action")
    if kind == "search":
        keyword = action.get("keyword")
        if isinstance(request_id, str) and isinstance(keyword, str) and keyword.strip():
            formulas = bool(parsed and action.get("formulas") is True)
            st.session_state[search_key] = _find_pdf_matches(
                db_path, document, keyword.strip(), formulas, parsed, request_id,
            )
    elif kind == "locate":
        search = st.session_state.get(search_key)
        index = action.get("index")
        if search and search["id"] == request_id and type(index) is int and 0 <= index < len(search["matches"]):
            _jump_to_pdf_match(jump_key, search["matches"][index], search["keyword"], pdf, search["formulas"])
    elif kind == "excerpt":
        hit = st.session_state.get(jump_key)
        if hit and hit.get("can_excerpt") and hit["serial"] == action.get("serial"):
            stage_excerpt(document["document_id"], hit["page"], hit["text"], hit["boxes"])
            st.session_state["library_pending_document_view"] = DETAIL_VIEWS[2]
    elif is_linked_textbook(document, db_path):
        document_id = document["document_id"]
        if kind == "book_page":
            page = action.get("page")
            if type(page) is int and 1 <= page <= document["page_count"]:
                st.session_state[f"library_book_page_{document_id}"] = {
                    "page": page, "items": list_pdf_page_questions(db_path, document, page),
                }
        elif kind in ("book_locate", "book_preview"):
            link_id = action.get("link_id")
            location = get_book_pdf_location(db_path, link_id, document_id=document_id) if isinstance(link_id, str) else None
            if location and location["document_id"] == document_id:
                if kind == "book_preview":
                    st.session_state["library_pending_book_preview"] = (document_id, location["question_id"])
                else:
                    _set_pdf_jump(jump_key, location["page"], location["boxes"], location["question_id"])


@st.fragment
def _reading_area(db_path, document, pdf, show_question=None):
    document_id = document["document_id"]
    jump_key = f"library_pdf_match_{document_id}"
    search_key = f"library_reader_search_{document_id}"
    reader_key = f"library_reader_{document_id}"
    parsed = parsed_page_count(db_path, document_id)
    keyword = st.session_state.pop("library_reader_initial_query", "").strip()
    if not keyword and search_key not in st.session_state:
        keyword = st.session_state.get(f"library_pdf_search_{document_id}", "").strip()
    if keyword and (document["has_text"] or parsed):
        st.session_state[search_key] = _find_pdf_matches(db_path, document, keyword, False, parsed, "initial")
    # Keep PDF bytes on the same origin and let the reader request byte ranges.
    url = runtime.get_instance().media_file_mgr.add(pdf, "application/pdf", "library.pdf.viewer")
    base_path = st.get_option("server.baseUrlPath").strip("/")
    url = f"/{base_path}{url}" if base_path else url
    PDF_READER(
        url=url, title=document["title"], jump=st.session_state.get(jump_key),
        searchable=bool(document["has_text"] or parsed), parsed=parsed,
        book_linked=is_linked_textbook(document, db_path), preview_available=bool(show_question),
        book_page=st.session_state.get(f"library_book_page_{document_id}"),
        search=st.session_state.get(search_key), key=reader_key,
        on_change=lambda: _handle_reader_action(db_path, document, pdf, parsed, reader_key, search_key, jump_key),
    )
    pending = st.session_state.pop("library_pending_book_preview", None)
    if show_question and pending and pending[0] == document_id:
        show_question(db_path, pending[1])
    if st.session_state.get("library_pending_document_view"):
        st.rerun()


@st.fragment
def _reader_file_actions(db_path, document, root, pdf):
    with st.container():
        st.markdown('<span class="mc-library-reader-actions" aria-hidden="true"></span>', unsafe_allow_html=True)
        download, explorer = st.columns([1, 1.65], gap="small", vertical_alignment="center")
        download.download_button(
            "下载 PDF", pdf, file_name=document["file_name"], mime="application/pdf",
            key="library_download", use_container_width=True,
            on_click=record_download, args=(db_path, document["document_id"]),
        )
        if explorer.button(
            "在资源管理器中显示", key="library_reveal_pdf", use_container_width=True,
            disabled=sys.platform != "win32",
        ):
            try:
                show_document_in_explorer(document_explorer_path(document, root))
            except FileNotFoundError:
                st.toast("找不到此 PDF 的本地文件。")
            except (OSError, ValueError):
                st.toast("无法在文件资源管理器中定位此 PDF。")


def _render_document(db_path, document_id, root, show_question=None, add_to_topic=None, render_stem=None):
    st.button(
        "← 返回资料目录", key="library_back", on_click=_set_library_state, args=("library_document_id", None),
    )
    document = get_document(db_path, document_id)
    if document is None:
        st.warning("这份资料已找不到。请返回目录。")
        return
    if reference_delta(db_path, document) is not None:
        st.info("本册为对照印本。题目来自同册的另一印次，已按页序调整定位，个别题文和插图可能不同。")

    heading, actions = st.columns([3, 1.35], vertical_alignment="center")
    with heading:
        st.markdown(
            f'<h2 class="mc-library-reader-title">{escape(document["title"])}</h2>',
            unsafe_allow_html=True,
        )
        metadata = _document_details(document)
        st.markdown(
            f'<p class="mc-library-meta">{escape(document["category"])}'
            f' · {document["page_count"]} 页{(" · " + metadata) if metadata else ""}</p>',
            unsafe_allow_html=True,
        )
    pending_view = st.session_state.pop("library_pending_document_view", None)
    if pending_view:
        st.session_state["library_document_view"] = pending_view
    if st.session_state.get("library_document_view") == "摘录与导览":
        st.session_state["library_document_view"] = DETAIL_VIEWS[2]
    st.session_state.setdefault("library_document_view", DETAIL_VIEWS[0])
    with st.container():
        st.markdown('<span class="mc-library-view-anchor" aria-hidden="true"></span>', unsafe_allow_html=True)
        view = st.radio("资料详情", DETAIL_VIEWS, horizontal=True, key="library_document_view", label_visibility="collapsed")

    def open_location(page, boxes, text):
        st.session_state["library_document_view"] = DETAIL_VIEWS[0]
        _set_pdf_jump(f"library_pdf_match_{document_id}", page, boxes, text)

    def locate_book(link_id):
        position = get_book_pdf_location(db_path, link_id, document_id=document_id)
        if position:
            open_location(position["page"], position["boxes"], position["question_id"])

    def save_for_excerpt(page, content, boxes):
        stage_excerpt(document_id, page, content, boxes)
        st.session_state["library_document_view"] = DETAIL_VIEWS[2]

    path = document_path(document, root)
    if view == DETAIL_VIEWS[1]:
        render_document_questions(db_path, document, open_location=open_location, locate_book=locate_book,
                                  save_for_excerpt=save_for_excerpt, show_question=show_question,
                                  add_to_topic=add_to_topic, render_stem=render_stem)
    elif view == DETAIL_VIEWS[2]:
        render_document_notes(db_path, document, path, open_location=open_location, save_for_excerpt=save_for_excerpt,
                              get_native_text=lambda page: get_page_text(db_path, document_id, page),
                              show_question=show_question)
    else:
        try:
            pdf = path.read_bytes()
        except OSError:
            st.error("资料的原始 PDF 不在本机存储中。")
            return
        with actions:
            _reader_file_actions(db_path, document, root, pdf)
        pending_match = st.session_state.pop("library_catalog_match", None)
        if pending_match and pending_match[0]["document_id"] == document_id:
            match, keyword, formulas = pending_match
            _jump_to_pdf_match(f"library_pdf_match_{document_id}", match, keyword, pdf, formulas)
        with st.container():
            st.markdown('<span class="mc-library-reader-split" aria-hidden="true"></span>', unsafe_allow_html=True)
            reader, guide = st.columns([2, 1], gap="medium")
            with reader:
                _reading_area(db_path, document, pdf, show_question)
            with guide:
                render_reading_guide(
                    db_path, document, path,
                    locate=lambda item: _set_pdf_jump(f"library_pdf_match_{document_id}", item["page"],
                                                     item["boxes"], item["text"], can_excerpt=True),
                )


def render_document_library(db_path, *, root=SOURCE_PDF_ROOT, show_question=None, add_to_topic=None, render_stem=None):
    st.markdown(LIBRARY_STYLES, unsafe_allow_html=True)
    if st.session_state.get("library_textbooks_open"):
        from components.textbook_downloads import render_downloads
        render_downloads(db_path, root, _open_document, render_stem=render_stem)
        return
    message = st.session_state.pop("library_notice", "")
    if message:
        st.toast(message)
    document_id = st.session_state.get("library_document_id")
    if document_id is not None:
        _render_document(db_path, document_id, root, show_question, add_to_topic, render_stem)
        return

    title, download, upload = st.columns([5, 1.3, 1], vertical_alignment="center")
    title.markdown('<div class="mc-library-masthead"><h2>图书馆</h2></div>', unsafe_allow_html=True)
    download.button("教材资源中心", key="library_download_textbooks", use_container_width=True,
                    on_click=_set_library_state, args=("library_textbooks_open", True))
    if upload.button("上传资料", key="library_upload", type="primary", use_container_width=True):
        _upload_document(db_path, root)
    _render_catalog(db_path, root)
