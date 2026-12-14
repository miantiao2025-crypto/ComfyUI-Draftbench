/**
 * 「CaiZidong视觉工场 预览」节点的面板（v1.5.16）
 *
 * 节点里显示三样东西：状态行、文本内容、图像缩略图。
 * 内容来自执行结果（后端 ui.text / ui.images），和画布自绘无关，
 * 所以缩放、换渲染器都不会被压扁——做法同 @ 素材缩略图条（DOM 控件）。
 *
 * v1.5.16 起面板有两条取数路径，互为兜底：
 * 1. 执行时的 executed 事件（onExecuted + 全局监听各接一次，用 signature 去重）；
 * 2. 节点创建 / 每次执行结束后向 /draftbench/preview_state 回读一次，
 *    刷新页面或重开工作流面板也不会退回默认提示。
 */

import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const TYPE = "DraftbenchPreview";
const STATE_URL = "/draftbench/preview_state";

const INPUT_LABELS = { text: "文本", image: "图像" };
const OUTPUT_LABELS = { text: "文本", images: "图像", status: "状态" };

function imgUrl(entry) {
  const params = new URLSearchParams({
    filename: entry.filename,
    subfolder: entry.subfolder || "",
    type: entry.type || "temp",
  });
  return `/view?${params.toString()}`;
}

/** ui 字段是列表；取最后一个（最新一次），兼容纯字符串和对象。 */
function pick(value) {
  if (Array.isArray(value)) {
    for (let i = value.length - 1; i >= 0; i -= 1) {
      const item = value[i];
      if (item !== null && item !== undefined && String(item) !== "") return String(item);
    }
    return "";
  }
  if (typeof value === "string") return value;
  return "";
}

function ensurePanel(node) {
  if (node.__draftbenchPreviewPanel) return node.__draftbenchPreviewPanel;

  const el = document.createElement("div");
  el.style.cssText = [
    "display:flex",
    "flex-direction:column",
    "gap:4px",
    "padding:4px 8px 6px",
    "box-sizing:border-box",
    "min-height:52px",
    "overflow:hidden",
  ].join(";");

  const status = document.createElement("div");
  status.style.cssText = "color:#7b8798;font:11px/1.4 system-ui,sans-serif;";
  status.textContent = "运行一次后在这里显示内容";

  const textBox = document.createElement("div");
  textBox.style.cssText = [
    "display:none",
    "color:#d8dee9",
    "font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace",
    "white-space:pre-wrap",
    "word-break:break-word",
    "max-height:140px",
    "overflow:auto",
    "border-left:2px solid #3b82f6",
    "padding-left:6px",
  ].join(";");

  const strip = document.createElement("div");
  strip.style.cssText = "display:flex;flex-wrap:wrap;gap:6px;";

  el.append(status, textBox, strip);

  const widget = node.addDOMWidget("__draftbenchPreview", "draftbench_preview", el, {
    serialize: false,
    hideOnZoom: false,
    getMinHeight: () => (textBox.style.display === "none" ? 46 : 96),
  });
  if (widget) {
    widget.serialize = false;
    if (widget.options) widget.options.serialize = false;
  }

  node.__draftbenchPreviewPanel = { widget, el, status, textBox, strip, signature: "" };
  return node.__draftbenchPreviewPanel;
}

/** 统一入口：文本 / 状态可能是列表也可能是字符串，图片是条目数组。 */
function render(node, payload) {
  if (!node || !payload) return;
  const panel = ensurePanel(node);

  const text = pick(payload.text).trim();
  const statusText = pick(payload.draftbench_status ?? payload.status);
  const images = Array.isArray(payload.images) ? payload.images.filter((i) => i && i.filename) : [];

  const signature = `${statusText}|${text}|${images.map((i) => i.filename).join(",")}`;
  if (signature === panel.signature) return;
  panel.signature = signature;

  if (statusText) panel.status.textContent = statusText;

  if (text) {
    panel.textBox.style.display = "block";
    panel.textBox.textContent = text;
  } else {
    panel.textBox.style.display = "none";
    panel.textBox.textContent = "";
  }

  panel.strip.replaceChildren();
  images.slice(0, 4).forEach((entry) => {
    const img = document.createElement("img");
    img.src = imgUrl(entry);
    img.loading = "lazy";
    img.style.cssText = [
      "width:56px",
      "height:56px",
      "object-fit:cover",
      "border-radius:4px",
      "border:1px solid #2c3441",
      "background:#171b22",
    ].join(";");
    panel.strip.appendChild(img);
  });

  // 「本次执行清空缓存」跑完自动取消，免得每次都清
  if (payload.draftbench_clear?.length) {
    const flag = node.widgets?.find((w) => w.name === "clear_cache");
    if (flag) flag.value = false;
  }

  const height = text ? 96 : 46;
  try {
    node.setSize([node.size[0], Math.max(node.size[1], height + 40)]);
  } catch (e) {
    /* 静默 */
  }
  app.graph?.setDirtyCanvas(true, true);
}

/** 向服务端回读这个节点上次的面板数据（刷新页面后靠它恢复）。 */
async function restore(node) {
  if (!node || node.id === undefined || node.id === null) return;
  try {
    const resp = await fetch(`${STATE_URL}?node_id=${encodeURIComponent(node.id)}`, {
      cache: "no-store",
    });
    if (!resp.ok) return;
    const data = await resp.json();
    if (data && (data.text || data.status || (data.images && data.images.length))) {
      render(node, {
        text: [data.text || ""],
        draftbench_status: [data.status || ""],
        images: data.images || [],
      });
    }
  } catch (e) {
    /* 拉不到就等执行事件，不影响正常使用 */
  }
}

function isPreviewNode(node) {
  return !!node && (node.comfyClass === TYPE || node.type === TYPE);
}

function allPreviewNodes() {
  return (app.graph?._nodes || []).filter(isPreviewNode);
}

app.registerExtension({
  name: "Draftbench.Preview",

  async setup() {
    // 兜底路径一：直接听原始事件，不依赖框架内部 onExecuted 的分发条件
    api.addEventListener("executed", (event) => {
      const detail = event?.detail || {};
      const output = detail.output;
      if (!output) return;
      const id = Number(detail.display_node ?? detail.node);
      const node = app.graph?.getNodeById?.(id);
      if (!isPreviewNode(node)) return;
      try {
        render(node, output);
      } catch (e) {
        console.warn("[CaiZidong视觉工场] 预览面板刷新失败", e);
      }
    });

    // 兜底路径二：一轮跑完向服务端回读，事件丢了也能显示
    api.addEventListener("execution_success", () => {
      allPreviewNodes().forEach((node) => restore(node));
    });
  },

  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData?.name !== TYPE) return;

    const onNodeCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const result = onNodeCreated?.apply(this, arguments);
      const node = this;
      setTimeout(() => {
        try {
          for (const input of node.inputs || []) {
            const label = INPUT_LABELS[input.name];
            if (label) input.label = label;
          }
          (node.outputs || []).forEach((output) => {
            const label = OUTPUT_LABELS[output.name];
            if (label) output.label = label;
          });
          ensurePanel(node);
          node.setSize([Math.max(node.size[0], 300), node.size[1]]);
          restore(node);
        } catch (e) {
          console.warn("[CaiZidong视觉工场] 预览面板初始化失败", e);
        }
      }, 0);
      return result;
    };

    const onExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      const result = onExecuted?.apply(this, arguments);
      try {
        render(this, message || {});
      } catch (e) {
        console.warn("[CaiZidong视觉工场] 预览面板刷新失败", e);
      }
      return result;
    };
  },
});