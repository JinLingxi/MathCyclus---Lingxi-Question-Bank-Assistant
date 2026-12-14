"""Keep scroll positions in the browser for the two SQLite selection views."""

SELECTION_SCROLL_SCRIPT = r"""
<script>
(() => {
    const win = window.parent;
    const doc = win.document;
    const selector = '.mc-db-selection-workspace[data-visit="__VISIT__"][data-surface="__SURFACE__"]';
    const marker = doc.querySelector(selector);
    if (!marker) return;

    const state = win.__mcSelectionScroll ??= { positions: new Map(), active: null };
    const { surface, visit } = marker.dataset;
    const newVisit = state.active?.visit !== visit || state.active?.surface !== surface;
    let owner = marker.parentElement;
    while (owner && !/^(auto|scroll|overlay)$/.test(win.getComputedStyle(owner).overflowY)) {
        owner = owner.parentElement;
    }
    owner ??= doc.scrollingElement;
    if (!owner) return;

    const filterMarker = Array.from(doc.querySelectorAll('.mc-db-browse-left-anchor'))
        .find(node => !node.closest('[data-stale="true"]'));
    const filters = filterMarker?.closest('[data-testid="stVerticalBlock"]');
    if (!newVisit && state.active?.marker === marker && state.active.filters === filters) return;
    state.active?.stop();
    const scrollOwner = owner === doc.scrollingElement ? win : owner;
    const position = state.positions.get(surface) ?? { top: 0, filters: 0 };
    let restoreFrame = 0;
    const isCurrent = () => marker.isConnected && marker.matches(selector) && !marker.closest('[data-stale="true"]');
    const remember = () => {
        if (!restoreFrame && isCurrent()) {
            state.positions.set(surface, { top: owner.scrollTop, filters: filters?.scrollTop ?? 0 });
        }
    };
    scrollOwner.addEventListener('scroll', remember, { passive: true });
    filters?.addEventListener('scroll', remember, { passive: true });
    state.active = {
        marker, surface, visit, filters,
        stop: () => {
            win.cancelAnimationFrame(restoreFrame);
            scrollOwner.removeEventListener('scroll', remember);
            filters?.removeEventListener('scroll', remember);
        },
    };

    if (newVisit && __RESTORE__) {
        // Wait for the streamed cards to participate in layout before setting scrollTop.
        restoreFrame = win.requestAnimationFrame(() => {
            restoreFrame = 0;
            if (!isCurrent()) return;
            owner.scrollTop = position.top;
            if (filters) filters.scrollTop = position.filters;
            remember();
        });
    }
})();
</script>
"""
