const el = id => document.getElementById(id);
const send = (type, data = {}) => parent.postMessage({isStreamlitMessage:true, type, ...data}, location.origin);
const names = {knowledge:"知识点", method:"方法"};
let args, nodes, selected, kind, part, tab, trail, parts, additions, recent, favorite;

function button(text, action, active) {
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = text;
  b.onclick = action;
  if (active !== undefined) b.setAttribute("aria-pressed", active);
  return b;
}

function loadList(key) {
  try {
    const ids = JSON.parse(localStorage.getItem("pilot-" + key) || "[]");
    return Array.isArray(ids) ? ids.filter(id => nodes.has(id)) : [];
  } catch { return []; }
}

function saveList(key, values) {
  try { localStorage.setItem("pilot-" + key, JSON.stringify(values)); }
  catch { el("message").textContent = "当前浏览器仅在本次选择中保留记录。"; }
}

function value(n) {
  return args.edit || !n.method ? n.id : n.method;
}

function selectedRow(n) {
  return selected.find(row => row.part === part && value(nodes.get(row.id)) === value(n));
}

function toggle(n) {
  const row = selectedRow(n);
  if (row) selected.splice(selected.indexOf(row), 1);
  else selected.push({id:n.id, part, evidence:""});
  if (el("used").checked && !n.count && row) {
    browser();
  } else {
    for (const check of el("browser").querySelectorAll("input[data-value]")) {
      if (check.dataset.value === value(n)) check.checked = !row;
    }
  }
  drawSelection();
}

function recommendations() {
  const points = args.edit ? selected.filter(row => row.part === part).map(row => row.id) : args.points;
  const ranked = new Map();
  for (const id of points) {
    for (const [method, count] of Object.entries(args.related[id] || {})) {
      ranked.set(method, (ranked.get(method) || 0) + count);
    }
  }
  return ranked;
}

function switchView(next) {
  tab = next;
  trail = [];
  el("search").value = "";
  draw();
}

function toolbar() {
  el("search").placeholder = "搜索" + names[kind] + "或上级目录";
  el("search").setAttribute("aria-label", el("search").placeholder);
  if (args.edit) {
    el("parts").replaceChildren(...parts.map(p => button(p || "整题", () => {
      part = p;
      switchView("目录");
    }, part === p)), button("＋ 小问", () => {
      el("newPart").hidden = !el("newPart").hidden;
      if (!el("newPart").hidden) el("partName").focus();
    }));
    el("kinds").replaceChildren(...Object.keys(names).map(k => button(names[k], () => {
      kind = k;
      switchView(kind === "method" && recommendations().size ? "相关推荐" : "目录");
    }, kind === k)));
  }
  const tabs = ["目录", "最近使用", "收藏"];
  if (kind === "method") tabs.splice(1, 0, "相关推荐");
  el("tabs").replaceChildren(...tabs.map(t => button(t, () => switchView(t), t === tab && !el("search").value)));
}

function showItem(n, pane, depth, expandable, fullPath) {
  const line = document.createElement("div");
  line.className = "item" + (trail[depth] === n.id ? " active" : "");
  const selectable = n.kind === kind || (!args.edit && kind === "knowledge" && n.kind === "module");
  if (selectable) {
    const check = document.createElement("input");
    check.type = "checkbox";
    check.dataset.value = value(n);
    check.checked = !!selectedRow(n);
    check.setAttribute("aria-label", "选择 " + n.path);
    check.onchange = () => toggle(n);
    line.append(check);
  }
  const label = button(n.name, () => {
    if (!expandable) return toggle(n);
    trail = trail.slice(0, depth);
    trail.push(n.id);
    browser();
    el("browser").scrollLeft = el("browser").scrollWidth;
  });
  label.title = n.path;
  label.setAttribute("aria-label", n.name);
  if (fullPath) {
    const caption = document.createElement("small");
    caption.textContent = n.path.split(" › ").slice(0,-1).join(" › ");
    label.append(caption);
  }
  line.append(label);
  if (selectable) {
    const count = document.createElement("span");
    count.className = "count";
    count.textContent = n.count + " 题";
    line.append(count);
    const star = button("", () => {
      const saved = favorite.includes(n.id);
      favorite = saved ? favorite.filter(id => id !== n.id) : [...favorite, n.id];
      saveList("favorite", favorite);
      if (tab === "收藏" && !el("search").value) browser();
      else updateStar();
    });
    function updateStar() {
      const saved = favorite.includes(n.id);
      star.textContent = saved ? "★" : "☆";
      star.setAttribute("aria-label", (saved ? "取消收藏 " : "收藏 ") + n.path);
      star.setAttribute("aria-pressed", saved);
    }
    star.className = "star";
    updateStar();
    line.append(star);
  }
  if (expandable || (args.edit && n.kind === "knowledge" && depth < 3 && !fullPath)) {
    const arrow = button("›", () => {
      trail = [...trail.slice(0, depth), n.id];
      browser();
      el("browser").scrollLeft = el("browser").scrollWidth;
    });
    arrow.className = "arrow";
    arrow.setAttribute("aria-label", "展开 " + n.path);
    line.append(arrow);
  }
  pane.append(line);
}

function browser(resetScroll = false) {
  const box = el("browser");
  const oldScroll = resetScroll ? [] : [...box.children].map(pane => [pane.dataset.parent, pane.scrollTop]);
  const fragment = document.createDocumentFragment();
  const term = el("search").value.trim().toLowerCase();
  const catalog = tab === "目录" && !term;
  const eligible = [...nodes.values()].filter(n => n.active &&
    (n.kind === kind || (!args.edit && kind === "knowledge" && n.kind === "module")) &&
    (!el("used").checked || n.count || selectedRow(n)));
  function makePane(parentId = "") {
    const pane = document.createElement("div");
    pane.className = "pane";
    pane.dataset.parent = parentId || "";
    fragment.append(pane);
    return pane;
  }
  if (catalog) {
    const visible = new Set();
    for (let n of eligible) {
      while (n && !visible.has(n.id)) {
        visible.add(n.id);
        n = nodes.get(n.parent);
      }
    }
    const children = new Map();
    for (const n of nodes.values()) {
      if (!visible.has(n.id)) continue;
      if (!children.has(n.parent)) children.set(n.parent, []);
      children.get(n.parent).push(n);
    }
    let parentId = null;
    for (let depth = 0; depth <= trail.length; depth++) {
      const pane = makePane(parentId);
      const rows = children.get(parentId) || [];
      for (const n of rows) showItem(n, pane, depth, children.has(n.id), false);
      if (!rows.some(n => n.id === trail[depth])) {
        trail.length = depth;
        break;
      }
      parentId = trail[depth];
    }
  } else {
    const pane = makePane();
    let rows;
    if (term) {
      rows = eligible.filter(n => n.path.toLowerCase().includes(term) || n.alias?.toLowerCase().includes(term))
        .sort((a,b) => Number(b.name.includes(term)) - Number(a.name.includes(term)) || b.count-a.count);
    } else if (tab === "相关推荐") {
      const rank = recommendations();
      rows = eligible.filter(n => rank.has(n.method)).sort((a,b) => rank.get(b.method)-rank.get(a.method));
    } else {
      rows = (tab === "收藏" ? favorite : recent).map(id => nodes.get(id)).filter(n => eligible.includes(n));
    }
    const shown = new Set();
    for (const n of rows) {
      if (shown.has(value(n))) continue;
      shown.add(value(n));
      showItem(n, pane, 0, false, true);
    }
  }
  box.replaceChildren(fragment);
  if (!box.firstChild.childElementCount) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = !term && tab === "相关推荐" ? "暂无共现记录，可从目录选择方法。" : "这里暂无可选标签。";
    box.firstChild.append(empty);
  }
  [...box.children].forEach((pane,i) => {
    if (oldScroll[i]?.[0] === pane.dataset.parent) pane.scrollTop = oldScroll[i][1];
  });
  const current = nodes.get(trail.at(-1));
  const canCreate = current && (kind === "knowledge" ? trail.length < 4 : current.kind === "pattern");
  el("create").hidden = !args.edit || !catalog || !canCreate;
  if (canCreate) el("name").placeholder = "在「" + current.name + "」下新增" + names[kind];
}

function draw() {
  toolbar();
  browser(true);
  drawSelection();
}

function drawSelection() {
  const list = el("selected");
  list.replaceChildren();
  for (const row of selected) {
    if (row.part !== part) continue;
    const n = nodes.get(row.id);
    const remove = button(n.name + " ×", () => toggle(n));
    remove.title = n.path;
    if (!args.edit) {
      list.append(remove);
      continue;
    }
    const group = document.createElement("div");
    group.className = "row";
    const evidence = document.createElement("input");
    evidence.placeholder = "标注依据（选填）";
    evidence.setAttribute("aria-label", n.name + "的标注依据");
    evidence.value = row.evidence;
    evidence.oninput = () => { row.evidence = evidence.value; };
    group.append(remove, evidence);
    list.append(group);
  }
  el("message").textContent = args.edit ? "当前" + (part || "整题") + "已选 " + list.childElementCount +
    " 项，全题共 " + selected.length + " 项" : "已选 " + selected.length + " 项";
}

let searchFrame;
function refreshSearch() {
  cancelAnimationFrame(searchFrame);
  searchFrame = requestAnimationFrame(() => {
    trail = [];
    toolbar();
    browser(true);
  });
}
el("search").oninput = event => { if (!event.isComposing) refreshSearch(); };
el("search").oncompositionend = refreshSearch;
el("used").onchange = () => { trail = []; draw(); };
el("newPart").onsubmit = event => {
  event.preventDefault();
  let name = el("partName").value.trim().replaceAll("(","（").replaceAll(")","）");
  if (/^[1-9]\d*$/.test(name)) name = "（" + name + "）";
  if (!/^（[1-9]\d*）(?:（(?:[ivxlcdm]+|[a-z]|[1-9]\d*)）)*$/.test(name)) {
    el("message").textContent = "请输入小问编号，例如（2）或（2）（i）。";
    return;
  }
  if (!parts.includes(name)) parts.push(name);
  part = name;
  el("newPart").hidden = true;
  el("partName").value = "";
  draw();
};
el("create").onsubmit = event => {
  event.preventDefault();
  const parent = nodes.get(trail.at(-1));
  const name = el("name").value.trim();
  if (!parent || !name) return;
  if ([...nodes.values()].some(n => n.kind === kind && n.parent === parent.id && n.name === name)) {
    el("message").textContent = "这个目录已有同名标签。";
    return;
  }
  const n = {id:"new-"+additions.length, parent:parent.id, kind, name, path:parent.path+" › "+name, count:0, active:true};
  additions.push(n);
  nodes.set(n.id,n);
  el("name").value = "";
  selected.push({id:n.id, part, evidence:""});
  browser();
  drawSelection();
};
el("clear").onclick = () => { selected = selected.filter(row => row.part !== part); draw(); };
el("reuse").onclick = () => {
  for (const id of args.previous) {
    const n = nodes.get(id);
    if (n?.active && !selectedRow(n)) selected.push({id,part,evidence:""});
  }
  draw();
};
function submit(action) {
  if (action !== "cancel") {
    recent = [...new Set([...selected.map(r=>r.id).reverse(), ...recent])].slice(0,30);
    saveList("recent", recent);
  }
  send("streamlit:setComponentValue", {dataType:"json", value:{action, selected, additions, nonce:Date.now()}});
}
for (const action of ["save","next","cancel"]) el(action).onclick = () => submit(action);
window.addEventListener("message", event => {
  if (event.source !== parent || event.origin !== location.origin || event.data?.type !== "streamlit:render") return;
  if (args) return;
  args = event.data.args;
  nodes = new Map(args.nodes.map(n=>[n.id,n]));
  kind = args.kind;
  parts = args.parts;
  part = parts[0];
  selected = args.selected;
  additions = [];
  recent = loadList("recent");
  favorite = loadList("favorite");
  el("editor").hidden = !args.edit;
  if (args.edit) el("context").textContent = "编辑 " + args.qid + " 的标签";
  else el("context").textContent = "筛选" + names[kind];
  el("used").checked = !args.edit;
  el("next").hidden = !args.next;
  el("reuse").hidden = !args.previous.length;
  el("save").textContent = args.edit ? "保存标签" : "确定";
  switchView(kind === "method" && recommendations().size ? "相关推荐" : "目录");
});
let lastHeight;
new ResizeObserver(() => {
  const height = Math.ceil(document.body.getBoundingClientRect().height) + 6;
  if (height !== lastHeight) send("streamlit:setFrameHeight", {height});
  lastHeight = height;
}).observe(document.body);
send("streamlit:componentReady",{apiVersion:1});
