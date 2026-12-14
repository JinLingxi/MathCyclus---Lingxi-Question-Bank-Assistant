const byId = id => document.getElementById(id);
const map = byId("map");
const viewport = byId("viewport");
const stage = byId("stage");
const left = byId("left");
const right = byId("right");
const root = byId("root");
const canvas = byId("edges");
const pen = canvas.getContext("2d");
let nodes = [];
let buttons = [root];
let scale = 1;
let signature;

function streamlit(type, data = {}) {
  window.parent.postMessage({isStreamlitMessage: true, type, ...data}, window.location.origin);
}

function drawEdges() {
  const width = stage.clientWidth;
  const height = stage.clientHeight;
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";
  pen.setTransform(ratio, 0, 0, ratio, 0, 0);
  pen.lineWidth = 1.15;
  pen.strokeStyle = "#8b75a4";
  pen.fillStyle = "#8b75a4";
  const bounds = stage.getBoundingClientRect();
  const unit = bounds.width / width;
  const localBox = node => {
    const box = node.getBoundingClientRect();
    return {
      left: (box.left - bounds.left) / unit,
      right: (box.right - bounds.left) / unit,
      centerY: ((box.top + box.bottom) / 2 - bounds.top) / unit,
    };
  };
  nodes.forEach(({parent}, index) => {
    const target = buttons[index + 1];
    const start = buttons[parent];
    const from = localBox(start);
    const to = localBox(target);
    const onLeft = left.contains(target);
    const x0 = parent === 0 && onLeft ? from.left : parent === 0 || onLeft ? from.right : from.left;
    const x1 = onLeft ? to.right : to.left;
    const bend = parent === 0 ? (x0 + x1) / 2 : x0 + (onLeft ? 6 : -6);
    const direction = onLeft ? -1 : 1;
    pen.beginPath();
    pen.moveTo(x0, from.centerY);
    pen.bezierCurveTo(bend, from.centerY, bend, to.centerY, x1, to.centerY);
    pen.stroke();
    pen.beginPath();
    pen.moveTo(x1, to.centerY);
    pen.lineTo(x1 - direction * 5, to.centerY - 2.8);
    pen.lineTo(x1 - direction * 5, to.centerY + 2.8);
    pen.closePath();
    pen.fill();
  });
}

function setScale(value) {
  const position = (viewport.scrollLeft + viewport.clientWidth / 2) / Math.max(1, viewport.scrollWidth);
  scale = Math.max(.75, Math.min(1.75, value));
  stage.style.zoom = scale;
  byId("smaller").disabled = scale <= .75;
  byId("larger").disabled = scale >= 1.75;
  viewport.scrollLeft = position * viewport.scrollWidth - viewport.clientWidth / 2;
  drawEdges();
}

function addFamily(index, node, main) {
  const family = document.createElement("div");
  family.className = "family";
  const relation = document.createElement("span");
  relation.className = "relation";
  relation.textContent = node.relation;
  const button = document.createElement("button");
  button.className = main ? "node main" : "node";
  button.type = "button";
  button.append(node.label);
  const page = document.createElement("span");
  page.className = "page";
  page.textContent = node.page ? `PDF 第 ${node.page} 页` : "正文位置待核对";
  button.append(page);
  button.disabled = !node.page;
  button.setAttribute("aria-label", `${node.label}，${page.textContent}`);
  button.addEventListener("click", async () => {
    if (document.fullscreenElement) await document.exitFullscreen();
    streamlit("streamlit:setComponentValue", {
      value: {index, nonce: `${Date.now()}-${performance.now()}`}, dataType: "json",
    });
  });
  const children = document.createElement("div");
  children.className = "children";
  children.hidden = true;
  family.append(relation, button, children);
  buttons.push(button);
  return {family, children};
}

function render(args) {
  const nextSignature = JSON.stringify(args);
  if (signature === nextSignature) return;
  signature = nextSignature;
  nodes = args.nodes;
  root.textContent = args.root;
  buttons = [root];
  left.replaceChildren();
  right.replaceChildren();
  const families = [null];
  let branchCount = 0;
  nodes.forEach((node, index) => {
    const main = node.parent === 0;
    const parts = addFamily(index + 1, node, main);
    if (main) {
      const lane = nodes.length === 1 || branchCount % 2 === 0 ? right : left;
      lane.append(parts.family);
      branchCount += 1;
    } else {
      const parent = families[node.parent].children;
      parent.append(parts.family);
      parent.hidden = false;
    }
    families.push(parts);
  });
  setScale(1);
}

byId("smaller").addEventListener("click", () => setScale(scale - .25));
byId("larger").addEventListener("click", () => setScale(scale + .25));
byId("fit").addEventListener("click", () => {
  setScale(1);
  if (viewport.scrollWidth > viewport.clientWidth) setScale(viewport.clientWidth / viewport.scrollWidth);
});
const expandButton = byId("expand");
expandButton.addEventListener("click", async () => {
  if (document.fullscreenElement) {
    await document.exitFullscreen();
  } else if (!map.classList.contains("expanded") && map.requestFullscreen) {
    try {
      await map.requestFullscreen();
      return;
    } catch {
      // Embedded readers may not have fullscreen permission.
    }
    map.classList.add("expanded");
  } else {
    map.classList.toggle("expanded");
  }
  expandButton.textContent = map.classList.contains("expanded") ? "收起画布" : "展开画布";
});
document.addEventListener("fullscreenchange", () => {
  expandButton.textContent = document.fullscreenElement ? "退出全屏" : "展开画布";
  drawEdges();
});

new ResizeObserver(drawEdges).observe(stage);
new ResizeObserver(() => {
  streamlit("streamlit:setFrameHeight", {height: Math.ceil(map.getBoundingClientRect().height)});
}).observe(map);
window.addEventListener("message", event => {
  if (event.source === window.parent && event.origin === window.location.origin && event.data.type === "streamlit:render") {
    render(event.data.args);
  }
});
streamlit("streamlit:componentReady", {apiVersion: 1});
