/**
 * 「CaiZidong视觉工场 设计稿导出 PSD/AI」与「CaiZidong视觉工场 长图拼接」的下载面板（v1.5.15）
 *
 * 两个节点执行完都会在 ui.draftbench_files 里带回刚写好的文件，这里按格式分组，
 * 每组挂一个按钮。点了走 /draftbench/download（后端带 Content-Disposition），
 * 浏览器直接存文件，不会把 .psd / .ai / 长图当网页打开。
 *
 * 面板用 DOM 控件（同预览节点 / @ 素材条），缩放画布不会被压扁。
 */

import { app } from "../../scripts/app.js";

const ROUTE = "/draftbench/download";

const NODE_FORMATS = {
  DraftbenchExport: [
    { key: "psd", text: "下载 PSD", tip: "Photoshop 稿，单图层 + 透明通道" },
    { key: "ai", text: "下载 AI", tip: "Illustrator 稿，PDF 兼容 + 透明蒙版" },
  ],
  DraftbenchLongImage: [
    { key: "png", text: "下载长图", tip: "纵向拼接后的长图（PNG）" },
  ],
  DraftbenchComposite: [
    { key: "png", text: "下载合成图", tip: "按版式坐标贴好素材的合成图（PNG）" },
  ],
};

function downloadUrl(entry) {
  const params = new URLSearchParams({
    filename: entry.filename,
    subfolder: entry.subfolder || "",
    type: entry.type || "output",
  });
  return `${ROUTE}?${params.toString()}`;
}

function saveOne(entry) {
  const link = document.createElement("a");
  link.href = downloadUrl(entry);
  link.download = entry.filename || "";
  link.rel = "noopener";
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  setTimeout(() => link.remove(), 0);
}

function ensurePanel(node, formats) {
  if (node.__draftbenchExportPanel) return node.__draftbenchExportPanel;

  const el = document.createElement("div");
  el.style.cssText = [
    "display:flex",
    "flex-direction:column",
    "gap:6px",
    "padding:6px 8px 8px",
    "box-sizing:border-box",
  ].join(";");

  const status = document.createElement("div");
  status.style.cssText = "color:#7b8798;font:11px/1.4 system-ui,sans-serif;";
  status.textContent = "运行一次后出现下载按钮";

  const row = document.createElement("div");
  row.style.cssText = "display:flex;gap:6px;";

  const buttons = {};
  for (const fmt of formats) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = fmt.text;
    btn.title = fmt.tip;
    btn.dataset.tip = fmt.tip;
    btn.style.cssText = [
      "flex:1 1 0",
      "min-width:0",
      "padding:5px 8px",
      "border-radius:5px",
      "border:1px solid #2c3441",
      "background:#22303f",
      "color:#cfd8e3",
      "font:12px/1.2 system-ui,sans-serif",
      "cursor:pointer",
      "transition:background .15s,border-color .15s",
    ].join(";");
    btn.addEventListener("mouseenter", () => {
      if (!btn.disabled) btn.style.background = "#2b3d50";
    });
    btn.addEventListener("mouseleave", () => {
      if (!btn.disabled) btn.style.background = "#22303f";
    });
    buttons[fmt.key] = btn;
    row.appendChild(btn);
  }

  el.append(row, status);

  const widget = node.addDOMWidget("__draftbenchExport", "draftbench_export", el, {
    serialize: false,
    hideOnZoom: false,
    getMinHeight: () => 62,
  });
  if (widget) {
    widget.serialize = false;
    if (widget.options) widget.options.serialize = false;
  }

  const files = {};
  formats.forEach((fmt) => {
    files[fmt.key] = [];
  });
  const panel = { widget, el, status, buttons, files, formats };
  node.__draftbenchExportPanel = panel;

  for (const fmt of formats) {
    const btn = buttons[fmt.key];
    btn.disabled = true;
    btn.style.opacity = "0.45";
    btn.style.cursor = "not-allowed";
    btn.addEventListener("click", () => {
      const list = panel.files[fmt.key] || [];
      if (!list.length) return;
      // 一次执行里有多张图时会生成多个文件，逐个触发（间隔一下，避免被浏览器拦）
      list.forEach((entry, i) => {
        if (i === 0) saveOne(entry);
        else setTimeout(() => saveOne(entry), i * 250);
      });
      const latest = list[list.length - 1];
      panel.status.textContent = `已开始下载 ${fmt.text.replace("下载 ", "")}：${latest.filename}`;
    });
  }

  return panel;
}

function setButton(btn, files) {
  const count = files.length;
  btn.disabled = count === 0;
  btn.style.opacity = count === 0 ? "0.45" : "1";
  btn.style.cursor = count === 0 ? "not-allowed" : "pointer";
  const tip = btn.dataset.tip || "";
  btn.title = count > 1 ? `${tip}（本次共 ${count} 个文件，点击逐个下载）` : tip;
}

function render(node, message, formats) {
  const panel = ensurePanel(node, formats);
  const files = Array.isArray(message?.draftbench_files) ? message.draftbench_files : [];

  const grouped = {};
  formats.forEach((fmt) => {
    grouped[fmt.key] = [];
  });
  for (const entry of files) {
    const key = String(entry?.format || "").toLowerCase();
    if (grouped[key]) grouped[key].push(entry);
  }
  panel.files = grouped;

  const signature = [files.map((f) => f?.filename).join(",")].join("|");
  if (signature === panel.signature) return;
  panel.signature = signature;

  formats.forEach((fmt) => setButton(panel.buttons[fmt.key], grouped[fmt.key]));

  const parts = [];
  for (const fmt of formats) {
    const list = grouped[fmt.key];
    if (!list.length) continue;
    const last = list[list.length - 1];
    parts.push(`${fmt.text.replace("下载 ", "")} ${list.length} 个（${last.size_mb}MB）`);
  }
  panel.status.textContent = parts.length
    ? `本次已保存 ${parts.join("、")}，点按钮下载`
    : "本次没有生成文件（保存开关关了吗）";

  try {
    node.setSize([node.size[0], Math.max(node.size[1], node.computeSize()[1])]);
  } catch (e) {
    /* 静默 */
  }
  app.graph?.setDirtyCanvas(true, true);
}

app.registerExtension({
  name: "Draftbench.Export",

  async beforeRegisterNodeDef(nodeType, nodeData) {
    const formats = NODE_FORMATS[nodeData?.name];
    if (!formats) return;

    const onNodeCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const result = onNodeCreated?.apply(this, arguments);
      const node = this;
      setTimeout(() => {
        try {
          ensurePanel(node, formats);
          node.setSize([Math.max(node.size[0], 320), node.size[1]]);
        } catch (e) {
          console.warn("[CaiZidong视觉工场] 下载面板初始化失败", e);
        }
      }, 0);
      return result;
    };

    const onExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      const result = onExecuted?.apply(this, arguments);
      try {
        render(this, message || {}, formats);
      } catch (e) {
        console.warn("[CaiZidong视觉工场] 下载按钮刷新失败", e);
      }
      return result;
    };
  },
});