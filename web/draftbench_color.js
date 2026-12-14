/**
 * 本行样式面板（v1.12.0 起的字色；v1.13.x 扩成「色 / 字体 / 字号 / 对齐」四件套）
 *
 * Python 侧控件一个没加：这里的每一项都写成行首标记（`[色=#C43E30 字体=黑体 字号=48px 对齐=右] 正文`），
 * 交给 v1.12.0 就有的 `parse_line()` 逐行解析。所以面板只是「写标记的快捷方式」。
 *
 * 作用范围：光标落在「文案」某一行里 → 自动切「第 N 行」，四项都只写这一行；点按钮切「全部」→ 改全局字色。
 *
 * 兼容两套渲染（v1.13.3 起）：
 *   - 原版 LiteGraph：`document` 捕获事件 + `[data-node-id]` 认节点；
 *   - Nodes 2.0：DOM 控件走 portal 挂载、事件会被拦，改用 400ms 轮询 + Vue prop / 值相等 / 几何位置兜底。
 */

import { app } from "../../scripts/app.js";
import { caretLine, parseMarkers, patchTextLine } from "./draftbench_marker.js";

const PRESETS = [
  { name: "白", hex: "#FFFFFF" },
  { name: "黑", hex: "#111111" },
  { name: "深灰", hex: "#444444" },
  { name: "浅灰", hex: "#C9C9C9" },
  { name: "米白", hex: "#F5EFE3" },
  { name: "品牌红", hex: "#C43E30" },
  { name: "品牌绿", hex: "#6F8F5E" },
  { name: "金", hex: "#C9A227" },
];
const CUSTOM = "自定义";
const FOLLOW = "跟随全局";
const ALIGNS = ["左上", "上", "右上", "左", "居中", "右", "左下", "下", "右下"];

// 字体控件拿不到选项时的兜底（与 draftbench/text_layer.py 的 _FONT_FILES 保持一致）
const FONT_FALLBACK = [
  "微软雅黑",
  "微软雅黑 粗体",
  "微软雅黑 细体",
  "黑体",
  "宋体",
  "等线",
  "思源黑体",
  "苹方",
  "文泉驿微米黑",
  "DejaVu Sans",
];

const TARGET_COLOR = "text_color";
const TARGET_TEXT = "text";
const TARGET_FONT = "font";

const CHIP_STYLE = [
  "flex:0 0 auto",
  "height:24px",
  "padding:0 7px",
  "border-radius:5px",
  "border:1px solid #3a4a5e",
  "background:#243140",
  "color:#9fb3c8",
  "font:12px/1.2 system-ui,sans-serif",
  "cursor:pointer",
].join(";");

const SELECT_STYLE = [
  "flex:1 1 0",
  "min-width:0",
  "height:24px",
  "padding:0 4px",
  "border-radius:5px",
  "border:1px solid #2c3441",
  "background:#1c2530",
  "color:#cfd8e3",
  "font:12px/1.2 system-ui,sans-serif",
].join(";");

const NUMBER_STYLE = [
  "flex:0 0 66px",
  "width:66px",
  "height:24px",
  "padding:0 4px",
  "border-radius:5px",
  "border:1px solid #2c3441",
  "background:#1c2530",
  "color:#cfd8e3",
  "font:12px/1.2 system-ui,sans-serif",
].join(";");

const ROW_STYLE = [
  "display:flex",
  "align-items:center",
  "gap:6px",
  "padding:2px 8px",
  "box-sizing:border-box",
  "font:12px/1.4 system-ui,sans-serif",
  "color:#cfd8e3",
].join(";");

const TAG_STYLE = "flex:0 0 44px;color:#8b97a6;";

function normalize(value) {
  let hex = String(value ?? "").trim().replace(/^#/, "").toUpperCase();
  if (hex.length === 3) hex = hex.split("").map((c) => c + c).join("");
  if (!/^[0-9A-F]{6}$/.test(hex)) return null;
  return `#${hex}`;
}

function presetName(hex) {
  const hit = PRESETS.find((p) => p.hex.toUpperCase() === hex);
  return hit ? hit.name : CUSTOM;
}

function findWidget(node, name) {
  return (node?.widgets || []).find((w) => w && w.name === name);
}

function elOf(widget) {
  if (!widget) return null;
  const el = widget.element || widget.inputEl || null; // inputEl 在新版是 deprecated 别名
  if (!el) return null;
  return el.tagName === "TEXTAREA" ? el : el.querySelector?.("textarea") || null;
}

function fontOptions(node) {
  const widget = findWidget(node, TARGET_FONT);
  const values = widget?.options?.values;
  const list = Array.isArray(values) ? values.filter((v) => typeof v === "string") : [];
  const merged = [];
  for (const name of [...list, ...FONT_FALLBACK]) {
    if (!merged.includes(name)) merged.push(name);
  }
  return merged;
}

/** 这一行的真值：优先 textarea（新版的真值在这），空的话再看控件镜像。 */
function textOf(node, row) {
  const ta = row.state.ta;
  const live = ta && ta.isConnected ? String(ta.value ?? "") : "";
  if (live.length) return live;
  return String(findWidget(node, TARGET_TEXT)?.value ?? "");
}

/** 写回文案：textarea 与镜像都写，先摆光标再派发 input，让官方逻辑同步 store。 */
function writeText(node, row, text, caret) {
  const ta = row.state.ta;
  const widget = findWidget(node, TARGET_TEXT);
  if (widget) widget.value = text;
  if (ta && ta.isConnected) {
    ta.value = text;
    if (typeof caret === "number") {
      try {
        ta.setSelectionRange(caret, caret);
      } catch (e) {
        /* 元素被重建时忽略 */
      }
    }
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  } else if (widget) {
    try {
      widget.callback?.(text);
    } catch (e) {
      /* 静默 */
    }
  }
}

function currentLineText(node, row) {
  if (row.state.line == null) return "";
  const lines = textOf(node, row).split("\n");
  return lines[row.state.line] ?? "";
}

function buildRows(node) {
  const wrap = document.createElement("div");
  wrap.style.cssText = "display:flex;flex-direction:column;gap:2px;box-sizing:border-box;";

  // ---- 第一行：范围 + 色板 + 取色器 + HEX
  const row1 = document.createElement("div");
  row1.style.cssText = ROW_STYLE;

  const chip = document.createElement("button");
  chip.type = "button";
  chip.textContent = "全部";
  chip.style.cssText = CHIP_STYLE;
  chip.title = "作用范围：点一下在「全部」与「第 N 行」之间切换（光标在文案某行里时自动是第 N 行）";

  const select = document.createElement("select");
  select.style.cssText = SELECT_STYLE;
  for (const preset of PRESETS) {
    const opt = document.createElement("option");
    opt.value = preset.name;
    opt.textContent = preset.name;
    opt.style.background = "#1c2530";
    select.appendChild(opt);
  }
  const customOpt = document.createElement("option");
  customOpt.value = CUSTOM;
  customOpt.textContent = CUSTOM;
  customOpt.style.background = "#1c2530";
  select.appendChild(customOpt);

  const picker = document.createElement("input");
  picker.type = "color";
  picker.style.cssText = [
    "width:34px",
    "height:24px",
    "padding:0",
    "border:1px solid #2c3441",
    "border-radius:5px",
    "background:#1c2530",
    "cursor:pointer",
  ].join(";");
  picker.title = "系统取色器：点开可选任意颜色";

  const label = document.createElement("span");
  label.style.cssText = "min-width:60px;text-align:right;color:#8b97a6;font-variant-numeric:tabular-nums;";
  label.textContent = "#FFFFFF";

  row1.append(chip, select, picker, label);

  // ---- 第二行：本行字体 + 本行字号(px)
  const row2 = document.createElement("div");
  row2.style.cssText = ROW_STYLE;

  const fontTag = document.createElement("span");
  fontTag.textContent = "字体";
  fontTag.style.cssText = TAG_STYLE;

  const fontSelect = document.createElement("select");
  fontSelect.style.cssText = SELECT_STYLE;
  fontSelect.title = "只给光标所在那一行加「字体=…」；选「跟随全局」把这一项去掉";

  const sizeTag = document.createElement("span");
  sizeTag.textContent = "字号";
  sizeTag.style.cssText = "flex:0 0 auto;color:#8b97a6;";

  const sizeInput = document.createElement("input");
  sizeInput.type = "number";
  sizeInput.min = "0";
  sizeInput.step = "1";
  sizeInput.placeholder = "自动";
  sizeInput.style.cssText = NUMBER_STYLE;
  sizeInput.title = "这一行的字号（px）：留空 = 跟随全局（0 = 按面积自适应）；填数字 = 固定像素";

  const sizeUnit = document.createElement("span");
  sizeUnit.textContent = "px";
  sizeUnit.style.cssText = "flex:0 0 auto;color:#6f7a88;";

  row2.append(fontTag, fontSelect, sizeTag, sizeInput, sizeUnit);

  // ---- 第三行：本行对齐 + 状态
  const row3 = document.createElement("div");
  row3.style.cssText = ROW_STYLE;

  const alignTag = document.createElement("span");
  alignTag.textContent = "对齐";
  alignTag.style.cssText = TAG_STYLE;

  const alignSelect = document.createElement("select");
  alignSelect.style.cssText = SELECT_STYLE;
  alignSelect.title = "只给光标所在那一行加「对齐=…」；选「跟随全局」把这一项去掉";

  const status = document.createElement("span");
  status.textContent = "待接上";
  status.style.cssText = "flex:0 0 auto;color:#6f7a88;font-size:11px;";

  row3.append(alignTag, alignSelect, status);

  wrap.append(row1, row2, row3);

  const widget = node.addDOMWidget("__draftbenchColor", "draftbench_color", wrap, {
    serialize: false,
    hideOnZoom: false,
    getMinHeight: () => 82,
  });
  if (widget) {
    widget.serialize = false;
    if (widget.options) widget.options.serialize = false;
  }

  return {
    wrap,
    chip,
    select,
    picker,
    label,
    fontSelect,
    sizeInput,
    alignSelect,
    status,
    state: { line: null, mode: "all", manual: false, ta: null, sig: "" },
    syncing: false,
  };
}

function fillSelect(select, values, withFollow) {
  const wanted = withFollow ? ["", ...values] : values;
  const same =
    select.options.length === wanted.length &&
    wanted.every((v, i) => select.options[i].value === v);
  if (same) return;
  const previous = select.value;
  select.innerHTML = "";
  if (withFollow) {
    const first = document.createElement("option");
    first.value = "";
    first.textContent = FOLLOW;
    first.style.background = "#1c2530";
    select.appendChild(first);
  }
  for (const value of values) {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = value;
    opt.style.background = "#1c2530";
    select.appendChild(opt);
  }
  select.value = previous;
}

function refreshChip(row) {
  const inLine = row.state.mode === "line" && row.state.line != null;
  row.chip.textContent = inLine ? `第${row.state.line + 1}行` : "全部";
  row.chip.style.background = inLine ? "#2f4a35" : "#243140";
  row.chip.style.color = inLine ? "#a9d7b3" : "#9fb3c8";
  row.chip.style.borderColor = inLine ? "#41694a" : "#3a4a5e";
}

/** 用当前行的标记回显 字体 / 字号 / 对齐；正在操作的那个控件不覆盖（避免抢掉用户的点选）。 */
function refreshLineControls(node, row, force = false) {
  const hasLine = row.state.line != null;
  const active = document.activeElement;
  const marks = hasLine ? parseMarkers(currentLineText(node, row), fontOptions(node)) : {};

  fillSelect(row.fontSelect, fontOptions(node), true);
  fillSelect(row.alignSelect, ALIGNS, true);

  if (force || active !== row.fontSelect) row.fontSelect.value = marks.font || "";
  if (force || active !== row.alignSelect) row.alignSelect.value = marks.align || "";
  if (force || active !== row.sizeInput) {
    row.sizeInput.value = marks.size != null ? String(marks.size) : "";
  }

  for (const control of [row.fontSelect, row.sizeInput, row.alignSelect]) {
    control.disabled = !hasLine;
    control.style.opacity = hasLine ? "1" : "0.5";
  }
}

function paintColor(row, hex) {
  row.syncing = true;
  try {
    row.picker.value = hex.toLowerCase();
    row.label.textContent = hex;
    row.select.value = presetName(hex);
  } finally {
    row.syncing = false;
  }
}

function syncFromWidget(node, row) {
  if (row.syncing) return;
  const target = findWidget(node, TARGET_COLOR);
  paintColor(row, normalize(target?.value) || "#FFFFFF");
}

function setGlobalHex(node, row, hex) {
  const target = findWidget(node, TARGET_COLOR);
  if (!target || !hex) return;
  if (normalize(target.value) !== hex) {
    target.value = hex;
    const el = target.element || target.inputEl;
    if (el && "value" in el && el.value !== hex) el.value = hex;
    try {
      target.callback?.(hex);
    } catch (e) {
      /* 静默 */
    }
  }
  paintColor(row, hex);
  app.graph?.setDirtyCanvas(true, true);
}

function applyLinePatch(node, row, key, value) {
  if (row.state.line == null) return false;
  const original = textOf(node, row);
  const ta = row.state.ta;
  const caret = ta?.selectionStart ?? original.length;
  const result = patchTextLine(original, row.state.line, key, value, fontOptions(node));
  if (!result || result.text === original) return true;

  const next = Math.max(0, Math.min(result.text.length, caret + result.delta));
  writeText(node, row, result.text, next);
  app.graph?.setDirtyCanvas(true, true);
  return true;
}

function applyColor(node, row, hex) {
  if (!hex) return;
  if (row.state.mode === "line" && row.state.line != null) {
    applyLinePatch(node, row, "color", hex);
    paintColor(row, hex); // 本行模式只显示这一行的色，不动全局
    refreshChip(row);
    return;
  }
  setGlobalHex(node, row, hex);
}

function updateCaret(node, row, ta) {
  const area = ta || row.state.ta || elOf(findWidget(node, TARGET_TEXT));
  if (!area) return;
  row.state.ta = area;
  const text = textOf(node, row);
  const line = caretLine(text, area.selectionStart ?? 0);
  row.state.line = line;
  if (line == null) {
    row.state.mode = "all";
    row.state.manual = false;
  } else if (!row.state.manual) {
    row.state.mode = "line";
  }
  refreshChip(row);

  const sig = `${line}|${text.length}|${line == null ? "" : currentLineText(node, row)}`;
  if (sig !== row.state.sig) {
    row.state.sig = sig;
    refreshLineControls(node, row, false);
  }

  if (!row.state.bound) {
    row.state.bound = true;
    if (row.status) {
      row.status.textContent = "已接上";
      row.status.style.color = "#7fa884";
    }
    console.info("[CaiZidong视觉工场] 文案光标跟踪已接上（v1.14.0）");
  }
}

function allNodes() {
  return app.graph?._nodes || app.graph?.nodes || [];
}

function nodeById(raw) {
  if (raw == null) return null;
  const id = Number(raw);
  if (!Number.isFinite(id)) return null;
  return app.graph?.getNodeById?.(id) || allNodes().find((n) => n?.id === id) || null;
}

function vueNodeId(el) {
  let cur = el;
  let guard = 0;
  while (cur && guard++ < 20) {
    const owner = cur.__vueParentComponent;
    if (owner) {
      let comp = owner;
      let depth = 0;
      while (comp && depth++ < 40) {
        const props = comp.props || {};
        const id = props.nodeId ?? props.node?.id ?? props["node-id"];
        if (id != null) return id;
        comp = comp.parent;
      }
    }
    cur = cur.parentElement;
  }
  return null;
}

/** 从 textarea 认出所属节点：四级兜底。 */
function findNodeForTextarea(ta) {
  if (!ta) return null;
  const multiline = ta.classList?.contains("comfy-multiline-input") ?? false;

  const host = ta.closest?.("[data-node-id]");
  const byAttr = nodeById(host?.dataset?.nodeId);
  if (byAttr?.__draftbenchColorRow) return byAttr;

  const byVue = nodeById(vueNodeId(ta));
  if (byVue?.__draftbenchColorRow) return byVue;

  const rows = allNodes().filter((n) => n?.__draftbenchColorRow);

  if (multiline) {
    const value = String(ta.value ?? "");
    const same = rows.find((n) => {
      const w = findWidget(n, TARGET_TEXT);
      return w && String(w.value ?? "") === value;
    });
    if (same) return same;
  }

  if (multiline && rows.length) {
    const taRect = ta.getBoundingClientRect?.();
    if (taRect && taRect.width > 0) {
      let best = null;
      let bestGap = Infinity;
      for (const n of rows) {
        const wrapRect = n.__draftbenchColorRow.wrap?.getBoundingClientRect?.();
        if (!wrapRect || !wrapRect.width) continue;
        const sameColumn = Math.abs(taRect.left - wrapRect.left) < Math.max(48, wrapRect.width * 0.25);
        const gap = wrapRect.top - taRect.bottom;
        if (sameColumn && gap > -8 && gap < 700 && gap < bestGap) {
          best = n;
          bestGap = gap;
        }
      }
      if (best) return best;
    }
  }

  if (multiline && rows.length === 1) return rows[0];
  return null;
}

function handleTextEvent(ev) {
  const target = ev?.target;
  if (!target || target.tagName !== "TEXTAREA") return;
  const node = findNodeForTextarea(target);
  const row = node?.__draftbenchColorRow;
  if (!row) return;
  updateCaret(node, row, target);
}

function ensureRow(node) {
  if (node.__draftbenchColorRow) return node.__draftbenchColorRow;
  if (!findWidget(node, TARGET_COLOR)) return null;

  const row = buildRows(node);
  node.__draftbenchColorRow = row;

  row.chip.addEventListener("click", () => {
    if (row.state.line == null) return;
    row.state.mode = row.state.mode === "line" ? "all" : "line";
    row.state.manual = row.state.mode === "all";
    refreshChip(row);
  });

  row.select.addEventListener("change", () => {
    if (row.syncing) return;
    const preset = PRESETS.find((p) => p.name === row.select.value);
    if (!preset) return; // 选「自定义」就等取色器
    applyColor(node, row, preset.hex);
  });

  row.picker.addEventListener("input", () => {
    if (row.syncing) return;
    applyColor(node, row, normalize(row.picker.value) || "#FFFFFF");
  });

  row.fontSelect.addEventListener("change", () => {
    if (row.state.line == null) return;
    applyLinePatch(node, row, "font", row.fontSelect.value || null);
    refreshLineControls(node, row, true);
  });

  const applySize = () => {
    if (row.state.line == null) return;
    const raw = String(row.sizeInput.value ?? "").trim().replace(/px$/i, "");
    if (!raw) {
      applyLinePatch(node, row, "size", null);
    } else {
      const num = Math.max(0, Math.round(Number(raw)));
      if (Number.isFinite(num)) applyLinePatch(node, row, "size", String(num));
    }
    refreshLineControls(node, row, true);
  };
  row.sizeInput.addEventListener("change", applySize);
  row.sizeInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      applySize();
      row.sizeInput.blur();
    }
  });

  row.alignSelect.addEventListener("change", () => {
    if (row.state.line == null) return;
    applyLinePatch(node, row, "align", row.alignSelect.value || null);
    refreshLineControls(node, row, true);
  });

  const target = findWidget(node, TARGET_COLOR);
  if (target) {
    const original = target.callback;
    target.callback = function () {
      const result = original?.apply(this, arguments);
      try {
        syncFromWidget(node, row);
      } catch (e) {
        /* 静默 */
      }
      return result;
    };
  }

  refreshChip(row);
  refreshLineControls(node, row, true);
  syncFromWidget(node, row);
  return row;
}

let captureBound = false;
let pollStarted = false;

function bindCapture() {
  if (captureBound) return;
  captureBound = true;
  for (const evt of ["click", "mouseup", "keyup", "input", "focusin", "select"]) {
    document.addEventListener(evt, handleTextEvent, true);
  }
  document.addEventListener("selectionchange", () => {
    const active = document.activeElement;
    if (active && active.tagName === "TEXTAREA") handleTextEvent({ target: active });
  });
}

/** 轮询兜底：Nodes 2.0 里事件会被拦，这里干脆不看事件，只看焦点在哪。 */
function startPolling() {
  if (pollStarted) return;
  pollStarted = true;
  setInterval(() => {
    const active = document.activeElement;
    if (!active || active.tagName !== "TEXTAREA") return;
    if (!(active.classList?.contains("comfy-multiline-input") ?? true)) return;
    const node = findNodeForTextarea(active);
    const row = node?.__draftbenchColorRow;
    if (!row) return;
    if (row.state.ta !== active) row.state.ta = active;
    updateCaret(node, row, active);
  }, 400);
}

app.registerExtension({
  name: "Draftbench.Color",

  setup() {
    bindCapture();
    startPolling();
  },

  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData?.name !== "DraftbenchComposite") return;
    bindCapture();
    startPolling();

    const onNodeCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const result = onNodeCreated?.apply(this, arguments);
      const node = this;
      setTimeout(() => {
        try {
          const row = ensureRow(node);
          if (row) node.setSize([Math.max(node.size[0], 380), node.size[1]]);
        } catch (e) {
          console.warn("[CaiZidong视觉工场] 字色选择器初始化失败", e);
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
          const row = ensureRow(node);
          if (row) {
            syncFromWidget(node, row);
            row.state.sig = "";
            refreshLineControls(node, row, true);
          }
        } catch (e) {
          /* 静默 */
        }
      }, 0);
      return result;
    };
  },
});