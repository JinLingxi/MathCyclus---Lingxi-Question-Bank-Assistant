"""Compact question metadata and source drawer."""

BROWSE_CARD_HEADER_CSS = r'''<style>
/* Keep the native edit action after the inline tags and note. */
div[data-testid="stVerticalBlock"]:has(> :is(div[data-testid="element-container"],div[data-testid="stElementContainer"]) .mc-db-inline-meta-anchor) {
    display: flex !important;
    flex-direction: row !important;
    flex-wrap: wrap !important;
    align-items: center !important;
    gap: .4rem .9rem !important;
}
div[data-testid="stVerticalBlock"]:has(> :is(div[data-testid="element-container"],div[data-testid="stElementContainer"]) .mc-db-inline-meta-anchor) > :is(div[data-testid="element-container"],div[data-testid="stElementContainer"]) {
    width: auto !important;
    max-width: 100% !important;
    min-width: 0 !important;
    flex: 0 1 auto !important;
}
div[data-testid="stVerticalBlock"]:has(> :is(div[data-testid="element-container"],div[data-testid="stElementContainer"]) .mc-db-inline-meta-anchor) > :is(div[data-testid="element-container"],div[data-testid="stElementContainer"]) > div {
    width: auto !important;
    max-width: 100% !important;
}
.mc-db-browse-meta.mc-db-inline-meta-anchor {margin: 0 !important;}
.mc-db-inline-meta-anchor > .mc-db-browse-note,
.mc-db-inline-meta-anchor > .mc-db-browse-pill {
    min-width: 0;
    max-width: 100%;
    overflow-wrap: anywhere;
}
.mc-db-inline-meta-anchor > .mc-db-browse-note {white-space: pre-line;}
/* Streamlit's Markdown renderer compensates paragraph spacing with a -1rem
   margin. These custom HTML blocks have no paragraph margin to compensate. */
div[data-testid="stMarkdownContainer"]:has(> :is(.mc-db-browse-meta,.mc-db-browse-note,.mc-db-browse-source,.mc-db-browse-title,.mc-db-browse-kicker,.mc-db-material-drawer-shell)) {
    margin: 0 !important;
}
.mc-db-browse-source {margin-top: 0 !important;}
.mc-db-browse-note {font-size: .86rem;line-height: 1.5;color: #4b5563;overflow-wrap: anywhere;}
div[data-testid="stVerticalBlock"]:has(> :is(div[data-testid="element-container"],div[data-testid="stElementContainer"]) .mc-db-browse-card-anchor) {gap: .55rem !important;}

/* The source summary spans the row below the four actions. */
.mc-db-material-drawer-shell.mc-db-material-drawer-action {
    min-height: 0;
    margin: 0;
}
.mc-db-material-drawer-action .mc-db-material-drawer {
    position: relative;
    width: 100%;
}
.mc-db-material-drawer-action .mc-db-material-drawer-body {
    position: absolute;
    top: 100%;
    right: 0;
    width: 100%;
    box-sizing: border-box;
}
.mc-db-material-drawer-action .mc-db-material-drawer summary {
    min-height: 2rem;
    padding: .35rem .55rem;
    border: 1px solid transparent;
    border-radius: 8px;
    background: transparent;
    box-shadow: none;
    transition: background .15s ease;
}
.mc-db-material-drawer-action .mc-db-material-drawer summary:hover,
.mc-db-material-drawer-action .mc-db-material-drawer[open] summary {
    background: #f9f7ff;
    border-color: #e4dff2;
    box-shadow: none;
}
.mc-db-material-drawer-action .mc-db-material-drawer[open] summary {
    border-radius: 9px 9px 0 0;
}
.mc-db-material-drawer-action .mc-db-material-drawer summary strong {
    white-space: normal;
    font-size: .82rem;
    font-weight: 600;
    color: #544675;
}
.mc-db-material-drawer-action .mc-db-material-drawer summary span {
    color: #6b6480;
    font-weight: 500;
}
.mc-db-material-drawer-action .mc-db-material-drawer summary::after {
    content: "";
    width: .42rem;
    height: .42rem;
    border-right: 1.5px solid #78649e;
    border-bottom: 1.5px solid #78649e;
    transform: translateY(-2px) rotate(45deg);
}
.mc-db-material-drawer-action .mc-db-material-drawer[open] summary::after {
    transform: translateY(2px) rotate(225deg);
}
@container mc-browse-card (max-width: 23rem) {
    .mc-db-material-drawer-action .mc-db-material-drawer summary span {
        grid-area: 2 / 1 / auto / -1;
        text-align: left;
        white-space: normal;
    }
}
.mc-db-material-drawer-action summary:focus-visible {
    outline: 2px solid #6d28d9;
    outline-offset: 2px;
}

/* Read-only cards still use the original drawer placement. */
div[data-testid="stVerticalBlockBorderWrapper"]:has(.mc-db-full-preview-anchor):not(:has(div[data-testid="stVerticalBlockBorderWrapper"] .mc-db-full-preview-anchor)) {
    position: relative !important;
}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.mc-db-full-preview-anchor):not(:has(div[data-testid="stVerticalBlockBorderWrapper"] .mc-db-full-preview-anchor)) :is(div[data-testid="element-container"],div[data-testid="stElementContainer"]):has(.mc-db-material-drawer-shell:not(.mc-db-material-drawer-action)) {
    position: absolute !important;
    top: 1rem;
    right: 1rem;
    width: min(31rem, 42%) !important;
    margin: 0 !important;
    z-index: 28;
}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.mc-db-full-preview-anchor):not(:has(div[data-testid="stVerticalBlockBorderWrapper"] .mc-db-full-preview-anchor)) :is(div[data-testid="element-container"],div[data-testid="stElementContainer"]):has(.mc-db-material-drawer-shell:not(.mc-db-material-drawer-action)) > div {width: 100% !important;}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.mc-db-full-preview-anchor):not(:has(div[data-testid="stVerticalBlockBorderWrapper"] .mc-db-full-preview-anchor)) .mc-db-material-drawer-shell:not(.mc-db-material-drawer-action) {
    min-height: 0;
    margin: 0;
}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.mc-db-full-preview-anchor):not(:has(div[data-testid="stVerticalBlockBorderWrapper"] .mc-db-full-preview-anchor)) .mc-db-material-drawer {width: 100%;}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.mc-db-full-preview-anchor):has(.mc-db-material-drawer-shell:not(.mc-db-material-drawer-action)):not(:has(div[data-testid="stVerticalBlockBorderWrapper"] .mc-db-full-preview-anchor)) .mc-db-browse-title {
    max-width: calc(58% - 1rem);
}
@media (max-width: 1100px) {
    div[data-testid="stVerticalBlockBorderWrapper"]:has(.mc-db-full-preview-anchor):not(:has(div[data-testid="stVerticalBlockBorderWrapper"] .mc-db-full-preview-anchor)) :is(div[data-testid="element-container"],div[data-testid="stElementContainer"]):has(.mc-db-material-drawer-shell:not(.mc-db-material-drawer-action)) {
        position: static !important;
        width: 100% !important;
    }
    div[data-testid="stVerticalBlockBorderWrapper"]:has(.mc-db-full-preview-anchor):not(:has(div[data-testid="stVerticalBlockBorderWrapper"] .mc-db-full-preview-anchor)) .mc-db-material-drawer-shell:not(.mc-db-material-drawer-action) {min-height: 2.25rem;}
    div[data-testid="stVerticalBlockBorderWrapper"]:has(.mc-db-full-preview-anchor):not(:has(div[data-testid="stVerticalBlockBorderWrapper"] .mc-db-full-preview-anchor)) .mc-db-browse-title {max-width: 100%;}
}
</style>'''
