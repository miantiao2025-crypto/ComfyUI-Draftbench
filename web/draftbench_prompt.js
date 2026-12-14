/**
 * 提示词框的 @ 素材帮手（DOM 版，v1.5.4）
 *
 * 文本生成 / 图像生成 / 视频生成 / 提示词（@ 素材）四个节点通用。
 *
 * 为什么用 DOM 而不是画布自绘：
 * ComfyUI 前端 1.59（GraphView 渲染器）不再按自绘控件的 computeSize 排版，
 * 画布上画的胶囊在它下面会被压扁甚至画不出来，点击也拿不到。改成 DOM 控件后，
 * 缩略图是真 <img>，点击是原生事件，缩放、换渲染器都不受影响。
 *
 * 两种引用方式：
 * 1. 点素材缩略图 —— 追加 @图1 到提示词
 * 2. 提示词框里打 @ —— 弹带缩略图的面板，点一下填进去
 */

import { app } from "../../scripts/app.js";

const GROUPS_BY_TYPE = {
  DraftbenchText: [
    { prefix: "image", kind: "图", color: "#3b82f6", glyph: null },
    { prefix: "video", kind: "视频", color: "#f97316", glyph: "▶" },
  ],
  DraftbenchImage: [{ prefix: "image", kind: "图", color: "#3b82f6", glyph: null }],
  DraftbenchVideo: [
    { prefix: "image", kind: "图", color: "#3b82f6", glyph: null },
    { prefix: "video", kind: "视频", color: "#f97316", glyph: "▶" },
    { prefix: "audio", kind: "音频", color: "#a855f7", glyph: "♪" },
  ],
  DraftbenchPrompt: [
    { prefix: "text", kind: "文本", color: "#84cc16", glyph: "T" },
    { prefix: "image", kind: "图", color: "#3b82f6", glyph: null },
    { prefix: "video", kind: "视频", color: "#f97316", glyph: "▶" },
    { prefix: "audio", kind: "音频", color: "#a855f7", glyph: "♪" },
  ],
  DraftbenchLayout: [{ prefix: "image", kind: "图", color: "#3b82f6", glyph: null }],
};

// 各节点里承载提示词的那个控件名（默认 "prompt"，版式框叫 "prompt_prefix"）
const TEXT_WIDGET = {
  DraftbenchLayout: "prompt_prefix",
};

function textWidgetName(node) {
  const type = node?.__draftbenchType || node?.type || node?.comfyClass;
  return TEXT_WIDGET[type] || "prompt";
}

const FIXED_BY_TYPE = {
  DraftbenchVideo: [
    { socket: "first_frame", kind: "首帧", color: "#14b8a6", glyph: null },
    { socket: "last_frame", kind: "尾帧", color: "#14b8a6", glyph: null },
  ],
  DraftbenchPrompt: [
    { socket: "first_frame", kind: "首帧", color: "#14b8a6", glyph: null },
    { socket: "last_frame", kind: "尾帧", color: "#14b8a6", glyph: null },
  ],
};

const NAME_ALIASES = {
  image: "image",
  图像: "image",
  图片: "image",
  video: "video",
  视频: "video",
  audio: "audio",
  音频: "audio",
  text: "text",
  文本: "text",
};

const KIND_ALIASES = {
  图: "图",
  图片: "图",
  图像: "图",
  image: "图",
  视频: "视频",
  video: "视频",
  音频: "音频",
  audio: "音频",
  文本: "文本",
  text: "文本",
  首帧: "首帧",
  first_frame: "首帧",
  尾帧: "尾帧",
  last_frame: "尾帧",
};
const UNIQUE_KINDS = new Set(["首帧", "尾帧"]);
const TOKEN_RE =
  /@\s*(图片|图像|视频|音频|文本|首帧|尾帧|图|image|video|audio|text|first_frame|last_frame)(?:[\s_]*(\d+))?/gi;

// ---------------------------------------------------------------- 连线
function isLinked(input) {
  if (!input) return false;
  const link = input.link;
  if (link == null) return false;
  if (typeof link === "object") return true;
  return link >= 0;
}

function getLink(node, linkId) {
  const graph = node.graph;
  if (!graph) return null;
  if (typeof graph.getLink === "function") {
    const link = graph.getLink(linkId);
    if (link) return link;
  }
  const links = graph.links;
  if (links) {
    if (typeof links.get === "function") return links.get(linkId) || null;
    return links[linkId] || null;
  }
  return null;
}

function sourceNodeOf(node, input) {
  if (!input) return null;
  let originId = null;
  if (typeof input.link === "object" && input.link) {
    originId = input.link.origin_id ?? input.link.originId ?? null;
  }
  if (originId == null) {
    const link = getLink(node, input.link);
    if (link && typeof link === "object") originId = link.origin_id ?? link.originId ?? null;
  }
  if (originId == null) return null;
  return node.graph?.getNodeById?.(originId) || null;
}

function previewUrls(node, input) {
  const src = sourceNodeOf(node, input);
  if (!src) return [];
  const urls = [];
  const push = (value) => {
    if (typeof value === "string" && value) urls.push(value);
    else if (value?.src) urls.push(value.src);
  };

  if (Array.isArray(src.imgs)) src.imgs.forEach(push);
  if (Array.isArray(src.images)) src.images.forEach(push);
  push(src.previewImage);

  const cache = app.nodePreviewImages;
  if (cache) {
    const value = typeof cache.get === "function" ? cache.get(src.id) : cache[src.id];
    if (Array.isArray(value)) value.forEach(push);
    else push(value);
  }
  return urls;
}

// ---------------------------------------------------------------- 引用清单
function socketKind(name) {
  const cleaned = String(name || "")
    .replace(/[\s_-]*\d+$/, "")
    .replace(/\s+/g, "")
    .toLowerCase();
  return NAME_ALIASES[cleaned] || null;
}

function collectRefs(node, type) {
  const refs = [];
  const inputs = node.inputs || [];

  for (const group of GROUPS_BY_TYPE[type] || []) {
    const mine = inputs.filter((input) => socketKind(input.name) === group.prefix && isLinked(input));
    mine.forEach((input, i) => {
      const urls = previewUrls(node, input);
      refs.push({
        token: `@${group.kind}${i + 1}`,
        badge: String(i + 1),
        kind: group.kind,
        color: group.color,
        glyph: group.glyph,
        thumbUrl: urls[Math.min(i, urls.length - 1)] || urls[0] || null,
      });
    });
  }

  for (const fixed of FIXED_BY_TYPE[type] || []) {
    const input = inputs.find((i) => i.name === fixed.socket);
    if (input && isLinked(input)) {
      const urls = previewUrls(node, input);
      refs.push({
        token: `@${fixed.kind}`,
        badge: fixed.kind,
        kind: fixed.kind,
        color: fixed.color,
        glyph: fixed.glyph,
        thumbUrl: urls[0] || null,
      });
    }
  }
  return refs;
}

function socketDebug(node) {
  return (node.inputs || [])
    .filter((i) => socketKind(i.name))
    .map((i) => `${i.name || "?"}${isLinked(i) ? "✓" : "✗"}`)
    .join(" ");
}

function usedTokens(node) {
  const widget = node.widgets?.find((w) => w.name === textWidgetName(node));
  const text = typeof widget?.value === "string" ? widget.value : "";
  const set = new Set();
  let match;
  TOKEN_RE.lastIndex = 0;
  while ((match = TOKEN_RE.exec(text)) !== null) {
    const kind = KIND_ALIASES[match[1].toLowerCase()];
    if (!kind) continue;
    set.add(UNIQUE_KINDS.has(kind) ? `@${kind}` : `@${kind}${parseInt(match[2] || "1", 10)}`);
  }
  return set;
}

function promptWidget(node) {
  return node.widgets?.find((w) => w.name === textWidgetName(node));
}

/**
 * 写回提示词：控件值是真值来源，再同步一次 DOM 文本域并派发 input，
 * 两种渲染器下都能立刻看到变化。
 */
function writePrompt(node, text, caret) {
  const widget = promptWidget(node);
  if (!widget) return;
  widget.value = text;
  const el = widget.inputEl;
  if (el && el.value !== text) {
    el.value = text;
    try {
      el.setSelectionRange(caret ?? text.length, caret ?? text.length);
    } catch (e) {
      /* 忽略 */
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }
  widget.callback?.(text);
  node.__draftbenchCaret = caret ?? text.length;
  node.setDirtyCanvas?.(true, true);
  app.graph?.setDirtyCanvas?.(true, true);
  refreshBar(node, node.__draftbenchType);
}

function appendToken(node, token) {
  insertToken(node, token);
}

// ---------------------------------------------------------------- 插入位置
/**
 * 素材记号插哪儿，取决于「光标现在在哪个框里」（v1.9.1）：
 * - 提示词框里 → 插在光标处（以前是傻乎乎追加到结尾）
 * - 版式框的「描述 / 正文」框里 → 插在那个框的光标处
 * - 没有任何框在编辑 → 退回提示词上次的光标位置
 */
function activeTextField() {
  const el = document.activeElement;
  if (!el || el === document.body) return null;
  const tag = (el.tagName || "").toLowerCase();
  if (tag === "textarea") return el;
  if (tag === "input") {
    const type = (el.type || "text").toLowerCase();
    return ["text", "search", "url", "email", "tel", "password"].includes(type) ? el : null;
  }
  return el.isContentEditable ? el : null;
}

function insertAtCaret(field, token) {
  if (field.isContentEditable) {
    const sel = window.getSelection?.();
    if (!sel || !sel.rangeCount) return false;
    const range = sel.getRangeAt(0);
    range.deleteContents();
    range.insertNode(document.createTextNode(`${token} `));
    range.collapse(false);
    sel.removeAllRanges();
    sel.addRange(range);
    field.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  }

  const value = typeof field.value === "string" ? field.value : "";
  const start = Number.isInteger(field.selectionStart) ? field.selectionStart : value.length;
  const end = Number.isInteger(field.selectionEnd) ? field.selectionEnd : start;
  const before = value.slice(0, start);
  const after = value.slice(end);
  const lead = before.length > 0 && !/\s$/.test(before) ? " " : "";
  const text = `${lead}${token} `;
  field.value = before + text + after;
  const caret = before.length + text.length;
  try {
    field.setSelectionRange(caret, caret);
  } catch (e) {
    /* 某些输入类型不支持选区，忽略 */
  }
  field.dispatchEvent(new Event("input", { bubbles: true }));
  return true;
}

function insertIntoPrompt(node, token, caret) {
  const widget = promptWidget(node);
  if (!widget) return;
  const el = widget.inputEl;
  const current = el ? el.value : typeof widget.value === "string" ? widget.value : "";
  const pos = Math.max(0, Math.min(caret ?? current.length, current.length));
  const before = current.slice(0, pos);
  const after = current.slice(pos);
  const lead = before.length > 0 && !/\s$/.test(before) ? " " : "";
  const text = `${lead}${token} `;
  const nextCaret = before.length + text.length;
  node.__draftbenchCaret = nextCaret;
  writePrompt(node, before + text + after, nextCaret);
}

function insertToken(node, token) {
  const promptEl = promptWidget(node)?.inputEl || null;
  const field = activeTextField();

  if (field && field !== promptEl) {
    if (insertAtCaret(field, token)) {
      refreshBar(node, node.__draftbenchType);
      return;
    }
  }

  const caret = field === promptEl && promptEl ? promptEl.selectionStart : node.__draftbenchCaret;
  insertIntoPrompt(node, token, caret);
}

// ---------------------------------------------------------------- @ 弹出面板
let pickerEl = null;
let pickerState = null;

function ensurePickerEl() {
  if (pickerEl) return pickerEl;
  pickerEl = document.createElement("div");
  pickerEl.setAttribute("data-draftbench", "at-picker");
  pickerEl.style.cssText = [
    "position:fixed",
    "z-index:10000",
    "display:none",
    "max-width:380px",
    "background:#171b22",
    "border:1px solid #39414f",
    "border-radius:10px",
    "box-shadow:0 14px 34px rgba(0,0,0,.6)",
    "padding:8px",
    "font:12px/1.35 system-ui,-apple-system,'Microsoft YaHei',sans-serif",
    "color:#dbe2ee",
    "user-select:none",
  ].join(";");
  document.body.appendChild(pickerEl);
  return pickerEl;
}

function hidePicker() {
  if (pickerEl) pickerEl.style.display = "none";
  pickerState = null;
}

function positionPicker() {
  const state = pickerState;
  if (!state || !pickerEl) return;
  const rect = state.textarea.getBoundingClientRect();
  const height = pickerEl.offsetHeight || 120;
  const top = Math.max(8, Math.min(rect.bottom + 6, window.innerHeight - height - 8));
  const left = Math.max(8, Math.min(rect.left, window.innerWidth - 390));
  pickerEl.style.top = `${top}px`;
  pickerEl.style.left = `${left}px`;
}

function renderPicker() {
  const el = ensurePickerEl();
  const state = pickerState;
  if (!state) return;
  el.replaceChildren();

  if (!state.items.length) {
    const empty = document.createElement("div");
    empty.style.cssText = "padding:8px 10px;color:#8b97a8;";
    empty.textContent = "没有可用素材，先接上素材再接 @";
    el.appendChild(empty);
    el.style.display = "block";
    return;
  }

  const grid = document.createElement("div");
  grid.style.cssText = "display:flex;flex-wrap:wrap;gap:6px;max-width:360px;";

  state.items.forEach((ref, i) => {
    const cell = document.createElement("div");
    cell.style.cssText = [
      "width:72px",
      "padding:4px",
      "border-radius:8px",
      "cursor:pointer",
      "text-align:center",
      `border:1px solid ${i === state.active ? "#3b82f6" : "transparent"}`,
      `background:${i === state.active ? "#1e293b" : "transparent"}`,
    ].join(";");

    const box = document.createElement("div");
    box.style.cssText = [
      "width:60px",
      "height:60px",
      "margin:0 auto",
      "border-radius:6px",
      "overflow:hidden",
      `background:${ref.color}33`,
      `border:1px solid ${ref.color}aa`,
      "display:flex",
      "align-items:center",
      "justify-content:center",
      "font-size:20px",
      `color:${ref.color}`,
    ].join(";");
    if (ref.thumbUrl) {
      const img = document.createElement("img");
      img.src = ref.thumbUrl;
      img.style.cssText = "width:100%;height:100%;object-fit:cover;display:block;";
      box.appendChild(img);
    } else {
      box.textContent = ref.glyph || "▦";
    }

    const label = document.createElement("div");
    label.style.cssText = "margin-top:3px;font-size:11px;color:#cbd5e1;";
    label.textContent = ref.token;

    cell.appendChild(box);
    cell.appendChild(label);
    cell.addEventListener("mousedown", (event) => {
      event.preventDefault();
      event.stopPropagation();
      applyPick(ref.token);
    });
    cell.addEventListener("mouseenter", () => {
      state.active = i;
      renderPicker();
    });
    grid.appendChild(cell);
  });

  el.appendChild(grid);
  el.style.display = "block";
  positionPicker();
}

function queryAfterAt() {
  const state = pickerState;
  if (!state) return "";
  const el = state.textarea;
  const caret = el.selectionStart ?? el.value.length;
  if (caret <= state.atIndex) return "";
  return el.value.slice(state.atIndex + 1, caret).trim();
}

function filterItems(node, type, query) {
  const all = collectRefs(node, type);
  if (!query) return all;
  const lower = query.toLowerCase();
  return all.filter((ref) => ref.token.toLowerCase().includes(lower) || ref.kind.includes(query));
}

function applyPick(token) {
  const state = pickerState;
  if (!state) return;
  const el = state.textarea;
  const caret = el.selectionStart ?? el.value.length;
  const before = el.value.slice(0, state.atIndex);
  const after = el.value.slice(caret);
  const next = `${before}${token} ${after}`;
  const node = state.node;
  hidePicker();
  writePrompt(node, next, before.length + token.length + 1);
}

function openPicker(node, type, textarea, atIndex) {
  pickerState = { node, type, textarea, atIndex, items: [], active: 0 };
  pickerState.items = filterItems(node, type, "");
  renderPicker();
}

function refreshPicker() {
  const state = pickerState;
  if (!state) return;
  const items = filterItems(state.node, state.type, queryAfterAt());
  state.items = items;
  state.active = Math.min(state.active, Math.max(0, items.length - 1));
  renderPicker();
}

function attachPromptListener(node, type) {
  const widget = promptWidget(node);
  const el = widget?.inputEl;
  if (!el) return false;
  if (el.__draftbenchAtHooked) return true;
  el.__draftbenchAtHooked = true;

  el.addEventListener("input", () => {
    const caret = el.selectionStart ?? 0;
    if (caret > 0 && el.value[caret - 1] === "@") {
      openPicker(node, type, el, caret - 1);
      return;
    }
    if (pickerState && pickerState.textarea === el) refreshPicker();
  });

  // 记住光标位置：点缩略图时如果焦点已经不在框里，就插到上次停的地方（v1.9.1）
  const rememberCaret = () => {
    const pos = el.selectionStart;
    if (Number.isInteger(pos)) node.__draftbenchCaret = pos;
  };
  ["keyup", "mouseup", "click", "select", "input", "blur"].forEach((name) =>
    el.addEventListener(name, rememberCaret),
  );

  el.addEventListener("keydown", (event) => {
    if (!pickerState || pickerState.textarea !== el) return;
    const items = pickerState.items || [];
    if (!items.length) return;
    const cols = 4;
    if (event.key === "Enter" || event.key === "Tab") {
      event.preventDefault();
      event.stopPropagation();
      applyPick(items[Math.min(pickerState.active, items.length - 1)].token);
    } else if (event.key === "Escape") {
      event.preventDefault();
      hidePicker();
    } else if (event.key === "ArrowRight") {
      pickerState.active = Math.min(pickerState.active + 1, items.length - 1);
      renderPicker();
    } else if (event.key === "ArrowLeft") {
      pickerState.active = Math.max(pickerState.active - 1, 0);
      renderPicker();
    } else if (event.key === "ArrowDown") {
      pickerState.active = Math.min(pickerState.active + cols, items.length - 1);
      renderPicker();
    } else if (event.key === "ArrowUp") {
      pickerState.active = Math.max(pickerState.active - cols, 0);
      renderPicker();
    }
  });

  el.addEventListener("blur", () => setTimeout(() => hidePicker(), 150));
  return true;
}

document.addEventListener(
  "mousedown",
  (event) => {
    if (!pickerEl || pickerEl.style.display === "none") return;
    if (pickerEl.contains(event.target)) return;
    if (pickerState && pickerState.textarea === event.target) return;
    hidePicker();
  },
  true,
);

// ---------------------------------------------------------------- 缩略图条（DOM）
function makeChip(node, ref, isUsed) {
  const chip = document.createElement("div");
  chip.style.cssText =
    "width:46px;display:flex;flex-direction:column;align-items:center;gap:2px;cursor:pointer;";

  const box = document.createElement("div");
  box.style.cssText = [
    "position:relative",
    "width:40px",
    "height:40px",
    "border-radius:6px",
    "overflow:hidden",
    `border:${isUsed ? "2px solid #22c55e" : `1px solid ${ref.color}`}`,
    `background:${ref.color}33`,
    "display:flex",
    "align-items:center",
    "justify-content:center",
    "font-size:16px",
    `color:${ref.color}`,
  ].join(";");

  if (ref.thumbUrl) {
    const img = document.createElement("img");
    img.src = ref.thumbUrl;
    img.draggable = false;
    img.style.cssText = "width:100%;height:100%;object-fit:cover;display:block;pointer-events:none;";
    box.appendChild(img);
  } else {
    const glyph = document.createElement("span");
    glyph.textContent = ref.glyph || "▦";
    glyph.style.pointerEvents = "none";
    box.appendChild(glyph);
  }

  const badge = document.createElement("span");
  badge.textContent = ref.badge.length > 2 ? ref.badge.slice(0, 2) : ref.badge;
  badge.style.cssText = [
    "position:absolute",
    "right:2px",
    "bottom:1px",
    "min-width:13px",
    "padding:0 3px",
    "border-radius:7px",
    `background:${isUsed ? "#22c55e" : "rgba(17,24,39,.85)"}`,
    "color:#fff",
    "font:bold 9px/13px system-ui,sans-serif",
    "text-align:center",
    "pointer-events:none",
  ].join(";");
  box.appendChild(badge);

  const label = document.createElement("div");
  label.textContent = ref.token;
  label.style.cssText = `font:10px/1.1 system-ui,sans-serif;color:${isUsed ? "#86efac" : "#9aa7b8"};pointer-events:none;`;

  chip.appendChild(box);
  chip.appendChild(label);

  chip.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    event.stopPropagation();
    appendToken(node, ref.token);
  });

  return chip;
}

function refreshBar(node, type) {
  const bar = node.__draftbenchBar;
  if (!bar || !type) return;

  const refs = collectRefs(node, type);
  const used = usedTokens(node);
  const signature = refs.map((r) => `${r.token}|${r.thumbUrl || ""}|${used.has(r.token) ? 1 : 0}`).join(";");
  if (signature === bar.signature) return;
  bar.signature = signature;

  bar.el.replaceChildren();
  if (!refs.length) {
    const hint = document.createElement("div");
    hint.style.cssText = "color:#7b8798;font:11px/1.4 system-ui,sans-serif;padding:2px 0;";
    const sockets = socketDebug(node);
    hint.textContent = sockets ? `未检测到已连接的素材：${sockets}` : "接上素材后这里会出现缩略图";
    bar.el.appendChild(hint);
    return;
  }
  refs.forEach((ref) => bar.el.appendChild(makeChip(node, ref, used.has(ref.token))));
}

function ensureBar(node, type) {
  node.__draftbenchType = type;
  if (!node.__draftbenchBar) {
    const el = document.createElement("div");
    el.style.cssText = [
      "display:flex",
      "flex-wrap:wrap",
      "gap:6px",
      "padding:4px 8px 6px",
      "box-sizing:border-box",
      "min-height:40px",
      "align-items:flex-start",
      "overflow:hidden",
    ].join(";");

    const widget = node.addDOMWidget("__atBar", "draftbench_bar", el, {
      serialize: false,
      hideOnZoom: false,
      getMinHeight: () => 46,
    });
    if (widget) {
      widget.serialize = false;
      if (widget.options) widget.options.serialize = false;
    }
    node.__draftbenchBar = { widget, el, signature: "" };
  }

  refreshBar(node, type);

  if (!attachPromptListener(node, type)) {
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      if (attachPromptListener(node, type) || tries > 25) clearInterval(timer);
    }, 200);
  }

  // 兜底轮询：渲染器不一定会回调 onConnectionsChange
  if (!node.__draftbenchTimer) {
    node.__draftbenchTimer = setInterval(() => {
      try {
        refreshBar(node, type);
      } catch (e) {
        /* 静默 */
      }
    }, 1200);
  }
}

app.registerExtension({
  name: "Draftbench.PromptAt",

  async beforeRegisterNodeDef(nodeType, nodeData) {
    const type = nodeData?.name;
    if (!type || !GROUPS_BY_TYPE[type]) return;

    const onNodeCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const result = onNodeCreated?.apply(this, arguments);
      const node = this;
      setTimeout(() => {
        try {
          ensureBar(node, type);
        } catch (e) {
          console.warn("[CaiZidong视觉工场] 素材缩略图初始化失败", e);
        }
      }, 0);
      return result;
    };

    const onConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const result = onConfigure?.apply(this, arguments);
      const node = this;
      setTimeout(() => {
        try {
          ensureBar(node, type);
        } catch (e) {
          /* 静默 */
        }
      }, 0);
      return result;
    };

    const onConnectionsChange = nodeType.prototype.onConnectionsChange;
    nodeType.prototype.onConnectionsChange = function () {
      const result = onConnectionsChange?.apply(this, arguments);
      try {
        const node = this;
        setTimeout(() => {
          try {
            ensureBar(node, type);
          } catch (e) {
            /* 静默 */
          }
        }, 50);
      } catch (e) {
        /* 静默 */
      }
      return result;
    };
  },
});