import { getDocument, GlobalWorkerOptions, TextLayer } from "./vendor/pdf.mjs";

const asset = name => new URL(`./vendor/${name}`, import.meta.url).href;
GlobalWorkerOptions.workerSrc = asset("pdf.worker.mjs");

const byId = id => document.getElementById(id);
const viewport = byId("viewport");
const pages = byId("pages");
const status = byId("status");
const zoom = byId("zoom");
const pageInput = byId("page");
const readerTools = document.querySelectorAll("button[data-reader-tool]");
const searchForm = byId("search-form");
const searchQuery = byId("search-query");
const searchKind = byId("search-kind");
const searchSubmit = byId("search-submit");
const searchResults = byId("search-results");
const searchMatches = byId("search-matches");
const searchStatus = byId("search-status");
const bookToggle = byId("book-toggle");
const bookPanel = byId("book-panel");
const bookMatches = byId("book-matches");
const bookPageStatus = byId("book-page-status");
const cssUnits = 96 / 72;
const defaultHeight = 1216;
const zoomLevels = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3];
let pdfTask, pdfUrl, title, slots = [], visible = new Set();
let selection, lastJump, scale = 1, currentPage = 1, scheduled = false;
let documentGeneration = 0;
let latestArgs, loadPromise, frameHeight;
let searchSequence = 0, pendingSearch, shownSearch;
let requestedBookPage, displayedBookPage, bookPageTimer;
let drag = null;

function endDrag(pointerId) {
  if (drag?.id !== pointerId) return;
  drag = null;
  viewport.classList.remove("is-dragging");
  if (viewport.hasPointerCapture(pointerId)) viewport.releasePointerCapture(pointerId);
}

function selectReaderTool(tool) {
  if (drag) endDrag(drag.id);
  viewport.dataset.tool = tool;
  for (const button of readerTools) {
    button.setAttribute("aria-pressed", String(button.dataset.readerTool === tool));
  }
  if (tool === "drag") window.getSelection()?.removeAllRanges();
}

function streamlit(type, data = {}) {
  window.parent.postMessage({isStreamlitMessage: true, type, ...data}, window.location.origin);
}

function showSearch(visible) {
  if (visible && !bookPanel.hidden) showBookPanel(false);
  searchResults.hidden = !visible;
  searchSubmit.setAttribute("aria-expanded", String(visible));
}

function requestBookPage() {
  if (bookPanel.hidden || currentPage === requestedBookPage) return;
  requestedBookPage = currentPage;
  bookPageStatus.textContent = `正在查阅第 ${currentPage} 页题目…`;
  bookMatches.replaceChildren();
  sendReaderAction({action: "book_page", page: currentPage});
}

function showBookPanel(visible) {
  bookPanel.hidden = !visible;
  bookToggle.setAttribute("aria-expanded", String(visible));
  clearTimeout(bookPageTimer);
  requestedBookPage = displayedBookPage = null;
  if (visible) {
    showSearch(false);
    requestBookPage();
  }
}

function updateBookPanel(args) {
  bookToggle.hidden = !args.book_linked;
  const data = args.book_page;
  if (bookPanel.hidden || !data || data.page !== requestedBookPage || data.page === displayedBookPage) return;
  displayedBookPage = data.page;
  bookPageStatus.textContent = data.items.length
    ? `PDF 第 ${data.page} 页 · ${data.items.length} 道题`
    : `PDF 第 ${data.page} 页暂无关联题目`;
  bookMatches.replaceChildren();
  for (const item of data.items) {
    const row = document.createElement("li");
    row.className = "book-match";
    const title = document.createElement("div");
    title.className = "book-match-title";
    const exercise = item.exercise.startsWith(item.column) || item.exercise.includes("·")
      ? item.exercise : [item.column, item.exercise].filter(Boolean).join(" ");
    title.textContent = [exercise, item.sub_number && `(${item.sub_number})`, item.question_id].filter(Boolean).join(" · ");
    const source = document.createElement("div");
    source.className = "book-match-source";
    const first = item.pages[0], last = item.pages.at(-1);
    const pdfPages = item.pages.length > 1 && last - first + 1 === item.pages.length
      ? `${first}–${last}` : item.pages.join("、");
    source.textContent = [item.printed_page && `书本第 ${item.printed_page} 页`, `PDF 第 ${pdfPages} 页`].filter(Boolean).join(" · ");
    const actions = document.createElement("div");
    actions.className = "book-match-actions";
    if (args.preview_available) {
      const preview = document.createElement("button");
      preview.type = "button";
      preview.textContent = "看题与解答";
      preview.addEventListener("click", () => sendReaderAction({action: "book_preview", link_id: item.id}));
      actions.append(preview);
    }
    const locate = document.createElement("button");
    locate.type = "button";
    locate.textContent = "定位原文";
    locate.addEventListener("click", () => sendReaderAction({action: "book_locate", link_id: item.id}));
    actions.append(locate);
    row.append(title, source, actions);
    bookMatches.append(row);
  }
}

function searchHint() {
  searchQuery.placeholder = searchQuery.disabled
    ? "暂无可检索内容"
    : searchKind.value === "formula" ? "输入公式的 LaTeX" : "查找正文";
}

function sendReaderAction(value) {
  streamlit("streamlit:setComponentValue", {
    value: {...value, sequence: ++searchSequence}, dataType: "json",
  });
}

function updateSearch(args) {
  searchQuery.disabled = searchKind.disabled = searchSubmit.disabled = !args.searchable;
  searchKind.options[1].disabled = !args.parsed;
  if (!args.parsed) searchKind.value = "text";
  searchKind.title = args.parsed ? `MinerU 已解析 ${args.parsed} 页` : "当前可搜索 PDF 文字层";
  searchHint();

  const search = args.search;
  if (!search || search.id === shownSearch || (pendingSearch && search.id !== pendingSearch)) return;
  if (!pendingSearch) {
    searchQuery.value = search.keyword;
    searchKind.value = search.formulas ? "formula" : "text";
    searchHint();
    showSearch(true);
  }
  pendingSearch = null;
  shownSearch = search.id;
  searchStatus.textContent = search.truncated ? "显示前 20 处匹配"
    : search.matches.length ? `找到 ${search.matches.length} 处匹配` : "没有找到匹配内容";
  searchMatches.replaceChildren();
  search.matches.forEach((match, index) => {
    const row = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "search-match";
    button.setAttribute("aria-label", `定位到第 ${match.page_number} 页：${match.excerpt}`);
    const page = document.createElement("span");
    page.className = "search-match-page";
    page.textContent = `第 ${match.page_number} 页`;
    const excerpt = document.createElement("span");
    excerpt.className = "search-match-excerpt";
    excerpt.textContent = match.excerpt;
    button.append(page, excerpt);
    button.addEventListener("click", () => {
      showSearch(false);
      viewport.focus({preventScroll: true});
      sendReaderAction({action: "locate", id: search.id, index});
    });
    row.append(button);
    searchMatches.append(row);
  });
}

function resizeFrame() {
  const narrow = document.documentElement.clientWidth <= 640;
  const height = Math.max(narrow ? 720 : defaultHeight, window.parent.innerHeight);
  if (frameHeight === height) return;
  frameHeight = height;
  streamlit("streamlit:setFrameHeight", {height});
}

function setPageSize(slot) {
  slot.el.style.width = `${slot.size.width * scale}px`;
  slot.el.style.height = `${slot.size.height * scale}px`;
}

function release(slot) {
  slot.renderToken += 1;
  slot.renderTask?.cancel();
  slot.textLayer?.cancel();
  slot.renderTask = null;
  slot.textLayer = null;
  slot.rendered = false;
  slot.el.replaceChildren();
  slot.page?.cleanup();
}

async function ensurePage(slot) {
  slot.pending ??= slot.document.getPage(slot.number).then(page => {
    slot.page = page;
    slot.size = page.getViewport({scale: 1});
    setPageSize(slot);
    return page;
  });
  return slot.pending;
}

function paintHighlight(slot) {
  slot.el.querySelector(".highlights")?.remove();
  if (selection?.page !== slot.number || !selection.boxes.length) return;
  const layer = document.createElement("div");
  layer.className = "highlights";
  layer.setAttribute("aria-hidden", "true");
  for (const [x0, y0, x1, y1] of selection.boxes) {
    const mark = document.createElement("span");
    mark.className = "highlight";
    Object.assign(mark.style, {
      left: `${x0 * 100}%`, top: `${y0 * 100}%`,
      width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%`,
    });
    layer.append(mark);
  }
  slot.el.append(layer);
}

async function render(slot) {
  if (slot.rendered) return;
  slot.rendered = true;
  const token = ++slot.renderToken;
  try {
    const page = await ensurePage(slot);
    if (token !== slot.renderToken) return;
    const layout = page.getViewport({scale});
    const canvas = document.createElement("canvas");
    const ratio = Math.min(window.devicePixelRatio || 1, Math.sqrt(12_000_000 / (layout.width * layout.height)));
    canvas.width = Math.max(1, Math.ceil(layout.width * ratio));
    canvas.height = Math.max(1, Math.ceil(layout.height * ratio));
    canvas.setAttribute("aria-hidden", "true");
    const text = document.createElement("div");
    text.className = "textLayer";
    text.style.setProperty("--total-scale-factor", layout.scale * layout.userUnit);
    slot.el.replaceChildren(canvas, text);
    slot.renderTask = page.render({canvas, viewport: layout, transform: [ratio, 0, 0, ratio, 0, 0]});
    slot.textLayer = new TextLayer({textContentSource: page.streamTextContent(), container: text, viewport: layout});
    paintHighlight(slot);
    await Promise.all([slot.renderTask.promise, slot.textLayer.render()]);
    if (token === slot.renderToken) slot.el.dataset.rendered = "true";
  } catch (error) {
    if (token !== slot.renderToken || error.name === "RenderingCancelledException") return;
    const message = document.createElement("p");
    message.className = "page-error";
    message.textContent = `第 ${slot.number} 页无法渲染，请下载原 PDF 查看。`;
    slot.el.replaceChildren(message);
  }
}

function slotAt(y) {
  let low = 0, high = slots.length - 1;
  while (low < high) {
    const mid = Math.floor((low + high + 1) / 2);
    if (slots[mid].el.offsetTop <= y) low = mid;
    else high = mid - 1;
  }
  return low;
}

function updateWindow() {
  scheduled = false;
  if (!slots.length) return;
  const top = viewport.scrollTop;
  currentPage = slotAt(top + Math.min(100, viewport.clientHeight / 3)) + 1;
  if (!bookPanel.hidden && currentPage !== requestedBookPage) {
    clearTimeout(bookPageTimer);
    bookPageTimer = setTimeout(requestBookPage, 150);
  }
  if (document.activeElement !== pageInput) pageInput.value = currentPage;
  byId("previous").disabled = currentPage <= 1;
  byId("next").disabled = currentPage >= slots.length;
  const first = slotAt(Math.max(0, top - 320));
  const last = slotAt(top + viewport.clientHeight + 320);
  const nearby = new Set(slots.slice(first, last + 1));
  for (const slot of visible) {
    if (!nearby.has(slot)) {
      release(slot);
      delete slot.el.dataset.rendered;
    }
  }
  visible = nearby;
  for (const slot of nearby) render(slot);
}

function scheduleWindow() {
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(updateWindow);
}

function fittedScale() {
  const {width, height} = slots[currentPage - 1].size;
  const byWidth = Math.max(0.2, (viewport.clientWidth - 38) / width);
  if (zoom.value === "width") return byWidth;
  if (zoom.value === "page") return Math.min(byWidth, Math.max(0.2, (viewport.clientHeight - 25) / height));
  return Number(zoom.value) * cssUnits;
}

function applyZoom() {
  if (!slots.length) return;
  const nextScale = fittedScale();
  if (Math.abs(nextScale - scale) < 0.001) return;
  const slot = slots[currentPage - 1];
  const relativeY = (viewport.scrollTop - slot.el.offsetTop) / scale;
  scale = nextScale;
  for (const page of visible) {
    release(page);
    delete page.el.dataset.rendered;
  }
  for (const page of slots) setPageSize(page);
  viewport.scrollTop = slot.el.offsetTop + relativeY * scale;
  scheduleWindow();
}

function stepZoom(direction) {
  const value = scale / cssUnits;
  const candidate = direction > 0
    ? zoomLevels.find(level => level > value + 0.01)
    : zoomLevels.findLast(level => level < value - 0.01);
  if (candidate === undefined) return;
  if (!Array.from(zoom.options).some(option => option.value === String(candidate))) {
    zoom.add(new Option(`${candidate * 100}%`, candidate));
  }
  zoom.value = candidate;
  applyZoom();
}

async function goToPage(number, box = null) {
  const slot = slots[Math.min(Math.max(1, number), slots.length) - 1];
  if (!slot) return;
  try { await ensurePage(slot); } catch { /* The renderer will show the page error. */ }
  if (slots[slot.number - 1] !== slot) return;
  const centerY = box ? Math.max(0, (box[1] + box[3]) / 2 * slot.el.clientHeight - viewport.clientHeight / 2) : 0;
  const centerX = box ? (box[0] + box[2]) / 2 * slot.el.clientWidth - viewport.clientWidth / 2 : 0;
  viewport.scrollTo({top: slot.el.offsetTop + centerY, left: slot.el.offsetLeft + centerX});
  scheduleWindow();
}

function chooseLocation(jump) {
  if (!jump || jump.serial === lastJump || !slots[jump.page - 1]) return;
  lastJump = jump.serial;
  const previous = selection;
  selection = jump;
  if (previous && slots[previous.page - 1]) paintHighlight(slots[previous.page - 1]);
  if (slots[jump.page - 1]) paintHighlight(slots[jump.page - 1]);
  byId("location").hidden = false;
  byId("hit-page").textContent = jump.boxes.length ? `命中第 ${jump.page} 页` : `已定位到第 ${jump.page} 页`;
  byId("save-hit-excerpt").hidden = !jump.can_excerpt;
  byId("clear").textContent = jump.boxes.length ? "清除高亮" : "清除定位";
  window.frameElement?.scrollIntoView({block: "start"});
  goToPage(jump.page, jump.boxes[0]);
}

async function openDocument(url) {
  const generation = ++documentGeneration;
  for (const slot of visible) release(slot);
  visible.clear();
  pdfTask?.destroy().catch(() => {});
  pages.replaceChildren();
  slots = [];
  currentPage = 1;
  selection = null;
  lastJump = null;
  byId("location").hidden = true;
  status.textContent = "正在读取 PDF…";
  status.hidden = false;
  pdfTask = getDocument({
    url, isEvalSupported: false, disableAutoFetch: true, disableStream: true,
    cMapUrl: asset("cmaps/"), cMapPacked: true, iccUrl: asset("iccs/"),
    standardFontDataUrl: asset("standard_fonts/"), wasmUrl: asset("wasm/"),
  });
  try {
    const pdf = await pdfTask.promise;
    const first = await pdf.getPage(1);
    if (generation !== documentGeneration) return;
    const initialSize = first.getViewport({scale: 1});
    const fragment = document.createDocumentFragment();
    slots = Array.from({length: pdf.numPages}, (_, index) => {
      const el = document.createElement("section");
      el.className = "pdf-page";
      el.setAttribute("aria-label", `第 ${index + 1} 页`);
      fragment.append(el);
      return {el, number: index + 1, document: pdf, size: initialSize, renderToken: 0};
    });
    if (viewport.clientWidth < initialSize.width * cssUnits + 38) zoom.value = "width";
    scale = fittedScale();
    for (const slot of slots) setPageSize(slot);
    pages.append(fragment);
    pageInput.max = pdf.numPages;
    byId("total").textContent = `/ ${pdf.numPages}`;
    status.hidden = true;
    scheduleWindow();
  } catch {
    if (generation === documentGeneration) status.textContent = "PDF 无法打开。可用页面上方的按钮下载原件。";
  }
}

window.addEventListener("message", async event => {
  if (event.source !== window.parent || event.origin !== window.location.origin || event.data?.type !== "streamlit:render") return;
  const args = latestArgs = event.data.args;
  title = args.title;
  resizeFrame();
  updateSearch(args);
  updateBookPanel(args);
  if (args.url !== pdfUrl) {
    pdfUrl = args.url;
    loadPromise = openDocument(pdfUrl);
  }
  await loadPromise;
  if (latestArgs === args) chooseLocation(args.jump);
});
viewport.addEventListener("scroll", scheduleWindow, {passive: true});
for (const button of readerTools) {
  button.addEventListener("click", () => selectReaderTool(button.dataset.readerTool));
}
viewport.addEventListener("pointerdown", event => {
  if (viewport.dataset.tool !== "drag" || event.pointerType !== "mouse" || event.button !== 0
      || !pages.contains(event.target)) return;
  event.preventDefault();
  viewport.focus({preventScroll: true});
  viewport.setPointerCapture(event.pointerId);
  drag = {
    id: event.pointerId, x: event.clientX, y: event.clientY,
    left: viewport.scrollLeft, top: viewport.scrollTop,
  };
  viewport.classList.add("is-dragging");
});
viewport.addEventListener("pointermove", event => {
  if (drag?.id !== event.pointerId) return;
  viewport.scrollLeft = drag.left + drag.x - event.clientX;
  viewport.scrollTop = drag.top + drag.y - event.clientY;
});
for (const eventName of ["pointerup", "pointercancel", "lostpointercapture"]) {
  viewport.addEventListener(eventName, event => endDrag(event.pointerId));
}
new ResizeObserver(() => { applyZoom(); scheduleWindow(); }).observe(viewport);
window.parent.addEventListener("resize", resizeFrame);
window.addEventListener("pagehide", () => window.parent.removeEventListener("resize", resizeFrame));
pageInput.addEventListener("change", () => goToPage(Number(pageInput.value) || 1));
byId("previous").addEventListener("click", () => goToPage(currentPage - 1));
byId("next").addEventListener("click", () => goToPage(currentPage + 1));
zoom.addEventListener("change", applyZoom);
byId("smaller").addEventListener("click", () => stepZoom(-1));
byId("larger").addEventListener("click", () => stepZoom(1));
searchForm.addEventListener("submit", event => {
  event.preventDefault();
  const keyword = searchQuery.value.trim();
  if (!keyword) return;
  pendingSearch = `${Date.now()}-${searchSequence + 1}`;
  searchMatches.replaceChildren();
  searchStatus.textContent = "正在查找…";
  showSearch(true);
  sendReaderAction({action: "search", id: pendingSearch, keyword, formulas: searchKind.value === "formula"});
});
searchKind.addEventListener("change", () => { searchHint(); showSearch(false); });
searchQuery.addEventListener("input", () => showSearch(false));
bookToggle.addEventListener("click", () => showBookPanel(bookPanel.hidden));
byId("close-book-panel").addEventListener("click", () => {
  showBookPanel(false);
  bookToggle.focus();
});
byId("close-search").addEventListener("click", () => {
  showSearch(false);
  searchQuery.focus();
});
document.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  if (!searchResults.hidden) {
    event.preventDefault();
    showSearch(false);
    searchQuery.focus();
  } else if (!bookPanel.hidden) {
    event.preventDefault();
    showBookPanel(false);
    bookToggle.focus();
  }
});
document.addEventListener("pointerdown", event => {
  if (!searchResults.hidden && !byId("reader-search").contains(event.target)) showSearch(false);
});
byId("clear").addEventListener("click", () => {
  const slot = slots[selection.page - 1];
  selection = null;
  paintHighlight(slot);
  byId("location").hidden = true;
});
byId("save-hit-excerpt").addEventListener("click", () => {
  if (selection?.can_excerpt) sendReaderAction({action: "excerpt", serial: selection.serial});
});
byId("copy").addEventListener("click", async () => {
  const citation = `《${title}》，PDF 第 ${selection.page} 页${selection.text ? `\n${selection.text}` : ""}`;
  try {
    await navigator.clipboard.writeText(citation);
    byId("announcements").textContent = "已复制定位。";
  } catch {
    window.prompt("复制定位", citation);
  }
});
streamlit("streamlit:componentReady", {apiVersion: 1});
resizeFrame();
