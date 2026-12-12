/**
 * 稿台 前端面板整理
 *
 * 只做两件事，且完全不改动 Python 侧的控件顺序：
 * 1. 把控件名换成中文（widget.label）
 * 2. 按「高级参数」开关与当前模式折叠无关控件（把 computeSize 压到 0 高度）
 *
 * 因为控件仍然留在 node.widgets 数组里，序列化顺序不变，旧工作流不会错位。
 */

import { app } from "../../scripts/app.js";

const PREFIX = "Draftbench";

// ---------------------------------------------------------------- 中文名
const LABELS = {
  DraftbenchConfig: {
    base_url: "接口地址",
    api_key: "密钥",
    api_key_file: "密钥文件",
    key_name: "Key名称",
    timeout: "超时(秒)",
    max_retries: "重试次数",
    proxy: "代理地址",
    extra_headers: "附加请求头",
    advanced: "高级参数",
  },
  DraftbenchText: {
    prompt: "提示词",
    model: "模型名",
    system_prompt: "系统提示词",
    video_mode: "视频送入方式",
    temperature: "温度",
    max_frames: "抽帧数量",
    frame_max_side: "抽帧边长",
    image_detail: "图像精度",
    top_p: "top_p",
    max_tokens: "最大输出长度",
    seed: "种子",
    extra_body: "额外字段",
    advanced: "高级参数",
  },
  DraftbenchPreview: {
    keep_last: "保留上次内容",
    clear_cache: "清空缓存",
  },
  DraftbenchImage: {
    prompt: "提示词",
    model: "模型名",
    negative_prompt: "反向提示词",
    size: "宽高比",
    resolution: "分辨率(K)",
    custom_width: "自定义宽",
    custom_height: "自定义高",
    n: "生成张数",
    quality: "画质",
    response_format: "返回格式",
    seed: "种子",
    endpoint: "接口路径",
    extra_body: "额外字段",
    advanced: "高级参数",
    transparent: "透明背景",
  },
  DraftbenchExport: {
    filename_prefix: "保存路径",
    mask: "透明蒙版",
    save_psd: "保存 PSD",
    save_ai: "保存 AI",
  },
  DraftbenchLongImage: {
    columns: "列数",
    tolerance: "分界容差",
    trim_top: "顶部裁切",
    target_width: "统一宽度",
    gap: "列间距",
    order: "拼接顺序",
    save: "保存长图",
    filename_prefix: "保存路径",
  },
  DraftbenchVideo: {
    prompt: "提示词",
    model: "模型名",
    duration: "时长(秒)",
    size: "分辨率",
    custom_width: "自定义宽",
    custom_height: "自定义高",
    fps: "帧率",
    seed: "种子",
    api_style: "协议类型",
    payload_mode: "参数模式",
    media_mode: "媒体处理",
    submit_path: "提交路径",
    query_path: "查询路径",
    content_path: "取片路径",
    poll_interval: "轮询间隔(秒)",
    max_wait: "最长等待(秒)",
    extra_body: "额外字段",
    filename_prefix: "保存路径",
    advanced: "高级参数",
    aspect: "宽高比",
    generate_audio: "生成音频",
    media_layout: "媒体格式",
    video_urls: "视频URL",
    resume_task_id: "续跑任务ID",
    audio_urls: "音频URL",
    auto_upload: "本地素材自动上传",
  },
  DraftbenchPrompt: {
    prompt: "提示词",
    strict: "悬空引用",
    advanced: "高级参数",
    prompt_count: "提示词框数量",
    prompt_in: "提示词 1",
    prompt_in_2: "提示词 2",
    prompt_in_3: "提示词 3",
    prompt_in_4: "提示词 4",
    prompt_in_5: "提示词 5",
    prompt_in_6: "提示词 6",
    prompt_in_7: "提示词 7",
    prompt_in_8: "提示词 8",
    prompt_in_9: "提示词 9",
    prompt_in_10: "提示词 10",
  },
  DraftbenchLayout: {
    editor_state: "画框",
    width: "画布宽",
    height: "画布高",
    prompt_prefix: "提示词开头",
    coord_mode: "坐标口径",
    image: "素材图",
  },
  DraftbenchGrid: {
    long_side: "最长边(px)",
    columns: "列数",
    gap: "间距(px)",
    fit: "填充方式",
    save: "保存宫格图",
    filename_prefix: "保存路径",
    image: "图像",
    mask: "透明蒙版",
  },
  DraftbenchComposite: {
    base: "底图",
    layout: "版式坐标",
    image: "素材图",
    fit: "填充方式",
    align: "对齐",
    padding: "内边距",
    radius: "圆角",
    box_slots: "贴入框号",
    save: "保存合成图",
    filename_prefix: "保存路径",
    alpha_mask: "透明蒙版",
    key_bg: "去背景",
    key_tolerance: "去背景容差",
    text: "文案",
    font: "字体",
    font_size: "字号(px)",
    line_gap: "行距",
    text_color: "字色",
    text_align: "文字对齐",
    auto_shrink: "自动缩字号",
    font_file: "字体文件",
    size_ratio: "字号比例(%)",
  },
  DraftbenchUpload: {
    folder: "上传目录",
    file_name: "文件名",
    image: "图像",
    video: "视频",
    audio: "音频",
    video_path: "视频路径",
    secret_id: "SecretId",
    secret_key: "SecretKey",
    bucket: "桶名",
    region: "地域",
  },
};

// 输出接点的中文名（只给需要区分的节点加，其余保持 RETURN_NAMES 原文）
const OUTPUT_LABELS = {
  DraftbenchLayout: {
    prompt: "提示词",
    markup: "标记图",
    mask: "透明蒙版",
    layout: "坐标JSON",
    preview: "预览",
    images: "素材透传",
  },
  DraftbenchComposite: {
    composite: "合成图",
    info: "说明",
    layers: "分层数据",
  },
  DraftbenchGrid: {
    grid: "宫格图",
    info: "说明",
  },
  DraftbenchUpload: {
    url: "公网URL",
    report: "上传说明",
  },
};

// ---------------------------------------------------------------- 高级项
const ADVANCED = {
  DraftbenchConfig: ["timeout", "max_retries", "proxy", "extra_headers", "api_key_file"],
  DraftbenchText: ["video_path", "max_frames", "frame_max_side", "image_detail", "top_p", "max_tokens", "seed", "extra_body"],
  DraftbenchImage: ["quality", "response_format", "seed", "endpoint", "extra_body"],
  DraftbenchVideo: ["payload_mode", "media_mode", "media_layout", "submit_path", "query_path", "content_path", "poll_interval", "max_wait", "resume_task_id", "extra_body"],
};

// ---------------------------------------------------------------- 模式联动
function inputConnected(node, name) {
  const input = node.inputs?.find((i) => i.name === name);
  return !!(input && input.link != null);
}

const MEDIA_SOCKET_RES = {
  prompt_in: /^prompt_in(_\d+)?$/,
  text: /^text(_\d+)?$/,
  image: /^image(_\d+)?$/,
  video: /^video(_\d+)?$/,
  audio: /^audio(_\d+)?$/,
  alpha_mask: /^alpha_mask(_\d+)?$/,
};

function anyMediaConnected(node, prefix) {
  const re = MEDIA_SOCKET_RES[prefix];
  return (node.inputs || []).some((i) => re.test(i.name) && i.link != null);
}

const PROMPT_BOX_MAX = 10;
const promptBoxName = (index) => (index <= 1 ? "prompt_in" : `prompt_in_${index}`);

const RULES = {
  DraftbenchPrompt(node, hidden, get) {
    // 「提示词框数量」决定露出几个框，多出来的收起来（值还留着，调回来就恢复）
    // 数量 0 = 一个都不露（0 是合法值，别被 `|| 2` 兜掉）
    const raw = Number(get("prompt_count"));
    const count = Math.max(0, Math.min(PROMPT_BOX_MAX, Number.isFinite(raw) ? raw : 2));
    for (let i = count + 1; i <= PROMPT_BOX_MAX; i++) hidden.add(promptBoxName(i));
  },
  DraftbenchText(node, hidden, get) {
    if (get("video_mode") === "原视频编码") {
      hidden.add("max_frames");
      hidden.add("frame_max_side");
    }
    if (inputConnected(node, "video")) hidden.add("video_path");
  },
  DraftbenchImage(node, hidden, get) {
    // v1.5.12：宽高比优先，只有选「自定义」时才需要填宽 / 高
    if (get("size") !== "自定义") {
      hidden.add("custom_width");
      hidden.add("custom_height");
    }
  },
  DraftbenchVideo(node, hidden, get, forceShow) {
    const style = get("api_style");
    if (style === "sync") {
      ["query_path", "content_path", "poll_interval", "max_wait"].forEach((n) => hidden.add(n));
    }
    if (style !== "openai_sora") hidden.add("content_path");

    // v1.5.12：宽高比优先，只有选「自定义」时才需要填宽 / 高
    if (get("aspect") !== "自定义") {
      hidden.add("custom_width");
      hidden.add("custom_height");
    }

    // 极简模式：所有生成参数都不发，相关控件一并收起来
    if (get("payload_mode") === "仅 model+prompt") {
      ["duration", "size", "custom_width", "custom_height", "fps", "seed", "aspect", "generate_audio"].forEach((n) => hidden.add(n));
    }

    // 方舟协议不认像素尺寸，自定义宽高只对「完整参数」有意义
    if (get("payload_mode") === "方舟 Seedance") {
      hidden.add("custom_width");
      hidden.add("custom_height");
    }

    if (anyMediaConnected(node, "video")) hidden.add("video_path");
  },
  DraftbenchLayout(node, hidden) {
    // 接上底图后，画布尺寸以底图为准，这两个框不再起作用
    if (inputConnected(node, "background")) {
      hidden.add("width");
      hidden.add("height");
    }
  },
};

// ---------------------------------------------------------------- 工具
function findWidget(node, name) {
  return node.widgets?.find((w) => w.name === name);
}

function setHidden(node, widget, hidden) {
  if (!widget) return;
  if (widget.__draftbenchHidden === hidden) return;
  widget.__draftbenchHidden = hidden;

  // Nodes 2.0（Vue 渲染）只看 hidden / options.hidden，老画布只看 computeSize，三样都设
  if (!("__draftbenchOrigHidden" in widget)) {
    widget.__draftbenchOrigHidden = widget.hidden;
    widget.__draftbenchOrigOptionsHidden = widget.options?.hidden;
  }
  if (hidden) {
    widget.hidden = true;
    if (widget.options) widget.options.hidden = true;
  } else {
    widget.hidden = widget.__draftbenchOrigHidden;
    if (widget.options) widget.options.hidden = widget.__draftbenchOrigOptionsHidden;
  }

  if (hidden) {
    widget.__draftbenchOrigComputeSize = widget.computeSize;
    widget.computeSize = () => [0, -4];
  } else if (widget.__draftbenchOrigComputeSize) {
    widget.computeSize = widget.__draftbenchOrigComputeSize;
  } else {
    delete widget.computeSize;
  }

  pushWidgetVisibility(node, widget);
}

// Nodes 2.0 用 Vue 重绘节点，控件显隐读的是前端 widget store 里的快照，
// 单纯改 widget.hidden 不会被读取。注册过的控件带有 setNodeId，
// 调用它会用本地 visibility 重新注册一次，从而把状态写回 store。
function pushWidgetVisibility(node, widget) {
  if (!node || !widget || typeof widget.setNodeId !== "function") return;
  if (widget.__draftbenchPushing) return;
  try {
    widget.__draftbenchPushing = true;
    widget.setNodeId(node.id);
  } catch (error) {
    console.warn("[稿台] 同步控件可见性失败", error);
  } finally {
    widget.__draftbenchPushing = false;
  }
}

function relayout(node) {
  if (node.__draftbenchRelayouting) return;
  node.__draftbenchRelayouting = true;
  try {
    const size = node.computeSize();
    node.setSize([Math.max(node.size[0], size[0]), size[1]]);
    app.graph?.setDirtyCanvas(true, true);
  } finally {
    node.__draftbenchRelayouting = false;
  }
}

function applyLabels(node, labels, outputLabels) {
  if (!node.widgets) return;
  if (labels) {
    for (const widget of node.widgets) {
      const label = labels[widget.name];
      if (label) widget.label = label;
    }
  }
  if (outputLabels) {
    (node.outputs || []).forEach((output) => {
      const label = outputLabels[output.name];
      if (label) output.label = label;
    });
  }
}

// ---------------------------------------------------------------- 核心
function applyVisibility(node) {
  const type = node.type || node.comfyClass;
  if (!type || !type.startsWith(PREFIX) || !node.widgets) return;

  const get = (name) => findWidget(node, name)?.value;
  const advOn = !!get("advanced");

  const hidden = new Set();
  const forceShow = new Set();
  const rule = RULES[type];
  if (rule) {
    try {
      rule(node, hidden, get, forceShow);
    } catch (e) {
      console.warn("[稿台] 规则执行异常", e);
    }
  }

  const advanced = ADVANCED[type] || [];
  const sig = [];
  for (const widget of node.widgets) {
    const isAdvanced = advanced.includes(widget.name);
    const shouldHide = (hidden.has(widget.name) || (isAdvanced && !advOn)) && !forceShow.has(widget.name);
    setHidden(node, widget, shouldHide);
    if (shouldHide) sig.push(widget.name);
  }

  // 隐藏项没变就别重排节点：版式框的画布每拖一下都会触发 onWidgetChanged
  const signature = sig.join(",");
  if (signature === node.__draftbenchHiddenSig) return;
  node.__draftbenchHiddenSig = signature;
  relayout(node);
}

// 数量控件改值时立刻重算，不依赖前端是否派发 onWidgetChanged
function hookCountWidget(node) {
  const widget = findWidget(node, "prompt_count");
  if (!widget || widget.__draftbenchCbHooked) return;
  widget.__draftbenchCbHooked = true;
  const original = widget.callback;
  widget.callback = function () {
    const result = typeof original === "function" ? original.apply(this, arguments) : undefined;
    try {
      applyVisibility(node);
    } catch (e) {
      /* 静默，避免打断前端 */
    }
    return result;
  };
}

// ---------------------------------------------------------------- 动态媒体接入点
/**
 * 每个分组（图像 / 视频 / 音频）各自维护：接入点数量 = 已连接数量 + 1。
 * 接上一个就自动长出下一个；从尾部拔掉空位就回收。
 *
 * 这些多出来的 socket 不在 INPUT_TYPES 里声明，ComfyUI 会把它们的值
 * 以 kwargs 的形式传给执行函数，Python 侧按 image_N / video_N / audio_N 的序号合并。
 */
const SOCKET_GROUPS = {
  DraftbenchImage: [{ prefix: "image", type: "IMAGE", label: "图像" }],
  DraftbenchVideo: [
    { prefix: "image", type: "IMAGE", label: "图像" },
    { prefix: "video", type: "VIDEO", label: "视频" },
    { prefix: "audio", type: "AUDIO", label: "音频" },
  ],
  DraftbenchPrompt: [
    { prefix: "prompt_in", type: "STRING", label: "提示词", min: 2, numbered: true },
    { prefix: "text", type: "STRING", label: "文本" },
    { prefix: "image", type: "IMAGE", label: "图像" },
    { prefix: "video", type: "VIDEO", label: "视频" },
    { prefix: "audio", type: "AUDIO", label: "音频" },
  ],
  DraftbenchComposite: [
    { prefix: "image", type: "IMAGE", label: "素材图" },
    { prefix: "alpha_mask", type: "MASK", label: "透明蒙版" },
  ],
  DraftbenchLayout: [{ prefix: "image", type: "IMAGE", label: "素材图" }],
  DraftbenchGrid: [
    { prefix: "image", type: "IMAGE", label: "图像", min: 4 },
    { prefix: "mask", type: "MASK", label: "透明蒙版" },
  ],
};

function syncMediaSockets(node, groups) {
  if (!node || node.__draftbenchSyncing || !groups) return;
  node.__draftbenchSyncing = true;
  try {
    for (const group of groups) syncOneGroup(node, group);
  } catch (e) {
    console.warn("[稿台] 动态接入点处理失败", e);
  } finally {
    node.__draftbenchSyncing = false;
  }
}

function syncOneGroup(node, group) {
  const { prefix, type, label } = group;
  const re = MEDIA_SOCKET_RES[prefix];
  if (!re) return;

  const mine = () => (node.inputs || []).filter((i) => re.test(i.name));

  if (mine().length === 0) node.addInput(prefix, type);
  let sockets = mine();

  const connected = sockets.filter((i) => i.link != null).length;
  // 拼图节点一上来就该能接 4 张，而不是连一张长一个（min）
  const want = Math.max(Number(group.min) || 0, connected + 1);

  // 从尾部回收多余的空位
  while (sockets.length > want) {
    const last = sockets[sockets.length - 1];
    if (!last || last.link != null) break;
    const idx = node.inputs.indexOf(last);
    if (idx < 0) break;
    node.removeInput(idx);
    sockets = mine();
  }

  // 补足空位
  while (sockets.length < want) {
    let maxIdx = 1;
    for (const s of sockets) {
      const m = s.name.match(new RegExp(`^${prefix}_(\\d+)$`));
      if (m) maxIdx = Math.max(maxIdx, parseInt(m[1], 10));
    }
    node.addInput(`${prefix}_${maxIdx + 1}`, type);
    sockets = mine();
  }

  sockets.forEach((s, i) => {
    s.label = group.numbered || i > 0 ? `${label} ${i + 1}` : label;
  });
}

// ---------------------------------------------------------------- 老工作流兜底
/**
 * 枚举控件的旧值如果已经不在候选列表里（比如分辨率从 1280x720 改成 720p），
 * 直接改成默认值，否则队列校验会报 invalid value。
 */
function migrateEnums(node) {
  if (!node.widgets) return;
  for (const widget of node.widgets) {
    const values = widget.options?.values;
    if (!Array.isArray(values) || values.length === 0) continue;
    if (!values.includes(widget.value)) {
      widget.value = values[0];
      console.info(`[稿台] 控件 ${widget.name} 的旧值已失效，重置为 ${values[0]}`);
    }
  }
}

/**
 * v1.5.7 起，图像 / 视频节点的「自定义尺寸 / 自定义分辨率」控件已从 Python 侧删除，
 * 只剩「自定义宽 / 自定义高」。旧工作流保存的 widgets_values 里仍然占着那一格，
 * 直接加载会让后面所有控件的值整体错位（时长变分辨率那种），所以这里按位置摘掉。
 */
const LEGACY_SIZE_INDEX = { DraftbenchImage: 5, DraftbenchVideo: 5 };

// seed 后面那个「生成后控制」不是 INPUT_TYPES 里的控件，但会混进 widgets_values，
// 数长度时得先把它刨掉，否则 +1 / -1 的判定会错，值就整体错位（接口路径变成 randomize）。
const CONTROL_VALUES = new Set(["fixed", "randomize", "increment", "decrement"]);

/**
 * v2.7.0 在「悬空引用」和「高级参数」之间插进了「提示词框数量」，
 * 老工作流的 widgets_values 里没有这一格，不补上的话后面所有值都会左移一位
 * （高级参数会吃到数字、提示词框会吃到 true）。
 */
function insertPromptCountValue(node, info) {
  if ((node?.type || node?.comfyClass) !== "DraftbenchPrompt") return;
  const values = info?.widgets_values;
  if (!Array.isArray(values) || values.length < 3) return;
  if (typeof values[2] !== "boolean") return; // 已经是新格式
  values.splice(2, 0, 2);
  console.info("[稿台] 已给老工作流补上「提示词框数量」= 2");
}

function repairLegacyValues(node, info) {
  const index = LEGACY_SIZE_INDEX[node?.type || node?.comfyClass];
  const values = info?.widgets_values;
  if (index == null || !Array.isArray(values) || !node.widgets) return null;

  // 有的前端不会给 seed 挂「生成后控制」控件，但 widgets_values 里仍然存着那个词
  // （fixed / randomize），这会让它后面所有值整体右移一格——接口路径就变成了 randomize。
  // 先把这格摘掉，让数组长度和真实控件对齐。
  const hasControlWidget = node.widgets.some((w) => w.name === "control_after_generate");
  if (!hasControlWidget) {
    const seedIdx = node.widgets.findIndex((w) => w.name === "seed" || w.name === "noise_seed");
    const next = seedIdx >= 0 ? String(values[seedIdx + 1] ?? "") : "";
    if (seedIdx >= 0 && CONTROL_VALUES.has(next)) {
      values.splice(seedIdx + 1, 1);
      console.info(`[稿台] 已对齐 seed 后面的「生成后控制」值（${next}），控件不会再整体错位`);
    }
  }

  const gap = values.length - node.widgets.length;
  if (gap === 0) return null;
  if (typeof values[index] !== "string") return null;

  // 多一格：v1.5.6 存的工作流，旧控件还在，宽度/高度已追加 → 摘掉旧那一格
  if (gap === 1) {
    const raw = values.splice(index, 1)[0];
    console.info("[稿台] 已移除旧「自定义尺寸」控件占用的那格值，控件值不会错位");
    return raw;
  }

  // 少一格：v1.5.5 及更早存的工作流，有旧控件、没有宽/高 → 换成宽/高两格
  if (gap === -1) {
    const raw = values.splice(index, 1)[0];
    values.push(0, 0);
    console.info("[稿台] 旧工作流缺「自定义宽 / 自定义高」，已补默认值 0");
    return raw;
  }

  return null;
}

/**
 * 兜底：万一历史上已经错位过（接口路径 / 额外字段里存着 randomize 这种控制词），
 * 把明显不可能的值清掉，免得提交时拼出奇怪的 URL。
 */
function sanitizeWidgets(node) {
  const paths = new Set(["endpoint", "submit_path", "query_path", "content_path", "video_path", "extra_body"]);
  for (const widget of node.widgets || []) {
    if (!paths.has(widget.name)) continue;
    const value = String(widget.value ?? "");
    if (CONTROL_VALUES.has(value)) {
      widget.value = "";
      console.info(`[稿台] 控件 ${widget.name} 里存着控制词 ${value}（旧版本错位留下的），已清空`);
    }
  }
}

/**
 * 把旧控件里的「1280x720」拆到「自定义宽 / 自定义高」上；两个新框已经有值就跳过。
 */
function migrateCustomSize(node, raw) {
  if (!raw) return;
  const width = findWidget(node, "custom_width");
  const height = findWidget(node, "custom_height");
  if (!width || !height) return;
  if (Number(width.value) > 0 || Number(height.value) > 0) return;

  const match = String(raw).match(/(\d+)\s*[x×*]\s*(\d+)/i);
  if (!match) return;
  width.value = parseInt(match[1], 10);
  height.value = parseInt(match[2], 10);
  console.info(
    `[稿台] 旧的自定义尺寸 ${match[0]} 已拆成 宽 ${width.value} / 高 ${height.value}`,
  );
}

// ---------------------------------------------------------------- Key名称（v2.1.0）
/**
 * 配置节点的「Key名称」是 Python 侧的原生 COMBO，候选来自密钥文件里的命名条目。
 * 这里只做两件事，都不碰控件顺序：
 *   1. 改完密钥文件、或换了「密钥文件」路径后，不必刷新浏览器，从 /draftbench/keys 同步候选
 *   2. 选中某个名称时，把「接口地址」同步成该条目里的地址——和 Python 侧的取值规则一致
 */
const KEY_NAME_WIDGET = "key_name";
const NO_KEY_NAME = "（不按名称）";

function widgetByName(node, name) {
  return (node.widgets || []).find((w) => w.name === name);
}

function syncKeyNameOptions(node) {
  const fileWidget = widgetByName(node, "api_key_file");
  const explicit = String(fileWidget?.value ?? "").trim();
  const url = explicit ? `/draftbench/keys?file=${encodeURIComponent(explicit)}` : "/draftbench/keys";
  return fetch(url, { cache: "no-store" })
    .then((resp) => (resp.ok ? resp.json() : null))
    .then((data) => {
      if (!data) return null;
      node.__dbKeys = data.entries || {};
      const widget = widgetByName(node, KEY_NAME_WIDGET);
      if (!widget || !Array.isArray(widget.options?.values)) return data;
      const options = Array.isArray(data.options) && data.options.length ? data.options : [NO_KEY_NAME];
      const keep = options.includes(widget.value) ? widget.value : options[0];
      widget.options.values = options;
      if (keep !== widget.value) widget.value = keep;
      node.setDirtyCanvas?.(true, true);
      return data;
    })
    .catch(() => null);
}

function applyKeyEntryToBaseUrl(node) {
  const widget = widgetByName(node, KEY_NAME_WIDGET);
  const base = widgetByName(node, "base_url");
  if (!widget || !base) return;
  const entry = (node.__dbKeys || {})[String(widget.value ?? "")];
  if (!entry || !entry.base_url) return;
  if (String(base.value ?? "").trim() === entry.base_url) return;
  base.value = entry.base_url;
  node.setDirtyCanvas?.(true, true);
  console.info(`[稿台] 已按 Key名称「${widget.value}」把接口地址同步为 ${entry.base_url}`);
}

app.registerExtension({
  name: "Draftbench.Layout",

  async beforeRegisterNodeDef(nodeType, nodeData) {
    const type = nodeData?.name;
    if (!type || !type.startsWith(PREFIX)) return;

    const labels = LABELS[type];
    const groups = SOCKET_GROUPS[type];
    const outLabels = OUTPUT_LABELS[type];

    const refresh = (node, withLabels) => {
      if (withLabels) applyLabels(node, labels, outLabels);
      migrateEnums(node);
      sanitizeWidgets(node);
      if (groups) syncMediaSockets(node, groups);
      applyVisibility(node);
      hookCountWidget(node);
    };

    const onNodeCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const result = onNodeCreated?.apply(this, arguments);
      const node = this;
      // 等控件全部生成后再收起来
      setTimeout(() => {
        try {
          refresh(node, true);
          if (type === "DraftbenchConfig") {
            syncKeyNameOptions(node).then(() => applyKeyEntryToBaseUrl(node));
          }
        } catch (e) {
          console.warn("[稿台] 初始化面板失败", e);
        }
      }, 0);
      return result;
    };

    const onConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function (info) {
      // 必须在原 onConfigure 之前摘掉旧控件那一格，否则后面所有控件都会错位
      let legacySize = null;
      try {
        legacySize = repairLegacyValues(this, info);
      } catch (e) {
        console.warn("[稿台] 旧控件值修复失败", e);
      }
      try {
        insertPromptCountValue(this, info);
      } catch (e) {
        console.warn("[稿台] 提示词框数量补值失败", e);
      }
      const result = onConfigure?.apply(this, arguments);
      const node = this;
      setTimeout(() => {
        try {
          refresh(node, true);
          migrateCustomSize(node, legacySize);
        } catch (e) {
          /* 静默，避免影响加载 */
        }
      }, 0);
      return result;
    };

    const onWidgetChanged = nodeType.prototype.onWidgetChanged;
    nodeType.prototype.onWidgetChanged = function () {
      const result = onWidgetChanged?.apply(this, arguments);
      try {
        applyVisibility(this);
        if (type === "DraftbenchConfig") {
          const name = typeof arguments[0] === "string" ? arguments[0] : arguments[0]?.name;
          if (name === KEY_NAME_WIDGET) applyKeyEntryToBaseUrl(this);
          if (name === "api_key_file") syncKeyNameOptions(this).then(() => applyKeyEntryToBaseUrl(this));
        }
      } catch (e) {
        /* 静默 */
      }
      return result;
    };

    if (type === "DraftbenchConfig") {
      const onGetExtraMenuOptions = nodeType.prototype.getExtraMenuOptions;
      nodeType.prototype.getExtraMenuOptions = function (canvas, options) {
        const result = onGetExtraMenuOptions?.apply(this, arguments);
        try {
          if (Array.isArray(options)) {
            options.push({
              content: "刷新 Key 名称列表（稿台）",
              callback: () => syncKeyNameOptions(this),
            });
          }
        } catch (e) {
          /* 静默 */
        }
        return result;
      };
    }

    const onConnectionsChange = nodeType.prototype.onConnectionsChange;
    nodeType.prototype.onConnectionsChange = function (slotType) {
      const result = onConnectionsChange?.apply(this, arguments);
      try {
        // slotType: 0=输出 1=输入
        if (groups && slotType === 1) syncMediaSockets(this, groups);
        applyVisibility(this);
      } catch (e) {
        /* 静默 */
      }
      return result;
    };
  },
});