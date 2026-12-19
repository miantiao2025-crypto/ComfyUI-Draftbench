/**
 * CaiZidong视觉工场 前端面板整理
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
    key_name: "密钥名称",
    timeout: "超时(秒)",
    max_retries: "重试次数",
    proxy: "代理地址",
    extra_headers: "附加请求头",
    advanced: "高级参数",
    text_model: "文案模型",
    image_model: "图像模型",
    audio_model: "音频模型",
    video_model: "视频模型",
    text_model_custom: "自定义文案模型",
    image_model_custom: "自定义图像模型",
    audio_model_custom: "自定义音频模型",
    video_model_custom: "自定义视频模型",
  },
  DraftbenchRHConfig: {
    rh_model: "内置模型",
    api_key: "密钥",
    api_key_file: "密钥文件",
    key_name: "密钥名称",
    timeout: "超时(秒)",
    max_retries: "重试次数",
    proxy: "代理地址",
    advanced: "高级参数",
    show_template: "输出模板",
    site: "站点",
    text_model: "文案模型",
    image_model: "图像模型",
    audio_model: "音频模型",
    video_model: "视频模型",
  },
  DraftbenchSpeech: {
    api_config: "接口配置",
    text: "文本",
    model: "模型名",
    speaker: "音色",
    format: "音频格式",
    sample_rate: "采样率",
    speech_rate: "语速",
    advanced: "高级参数",
    extra_body: "额外字段",
    filename_prefix: "保存路径",
  },
  DraftbenchSong: {
    api_config: "接口配置",
    title: "歌名",
    lyrics: "歌词",
    tags: "风格",
    model: "模型名",
    advanced: "高级参数",
    extra_body: "额外字段",
    filename_prefix: "音频路径",
    cover_prefix: "封面路径",
  },
  DraftbenchText: {
    api_config: "接口配置",
    prompt: "提示词",
    model: "模型名",
    system_prompt: "系统提示词",
    image: "参考图",
    video: "视频",
    video_path: "视频路径",
    video_mode: "视频送入方式",
    temperature: "温度",
    max_frames: "抽帧数量",
    frame_max_side: "抽帧边长",
    image_detail: "图像精度",
    top_p: "核采样",
    max_tokens: "最大输出长度",
    seed: "种子",
    extra_body: "额外字段",
    advanced: "高级参数",
  },
  DraftbenchPreview: {
    text: "文本",
    image: "图像",
    keep_last: "保留上次内容",
    clear_cache: "清空缓存",
  },
  DraftbenchImage: {
    api_config: "接口配置",
    prompt: "提示词",
    model: "模型名",
    image: "参考图",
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
    markup: "标记图",
    layout_ratio: "宽高比·版式框",
    resolution_in: "分辨率·画幅",
  },
  DraftbenchExport: {
    image: "图像",
    filename_prefix: "保存路径",
    mask: "透明蒙版",
    save_psd: "保存 PSD",
    save_ai: "保存 AI",
    layers: "分层数据",
  },
  DraftbenchLongImage: {
    image: "图像",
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
    api_config: "接口配置",
    prompt: "提示词",
    model: "模型名",
    image: "参考图",
    first_frame: "首帧",
    last_frame: "尾帧",
    video: "视频",
    audio: "音频",
    video_path: "视频路径",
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
    video_urls: "视频地址",
    resume_task_id: "续跑任务编号",
    audio_urls: "音频地址",
    auto_upload: "本地素材自动上传",
    aspect_in: "宽高比·画幅",
    size_in: "清晰度·画幅",
  },
  DraftbenchRatio: {
    ratio: "宽高比",
    image_resolution: "图像分辨率",
    video_resolution: "视频清晰度",
  },
  DraftbenchPrompt: {
    prompt: "提示词",
    strict: "悬空引用",
    advanced: "高级参数",
    first_frame: "首帧",
    last_frame: "尾帧",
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
    background: "底图",
    bboxes: "画框数据",
    prompt_prefix: "提示词开头",
    coord_mode: "坐标口径",
    image: "素材图",
    size: "画布比例",
    resolution: "画布分辨率(K)",
    bg_fit: "图片适配",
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
    secret_id: "密钥编号",
    secret_key: "密钥密码",
    bucket: "桶名",
    region: "地域",
  },
};

// 输出接点名字统一由 Python 侧 RETURN_NAMES 提供（全中文），这里不再另行覆盖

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

// v2.16.0：配置节点上三类模型的「下拉 → 自定义输入框」配对，选「自定义…」才露手填框
const CUSTOM_MODEL = "自定义…";
const MODEL_COMBO_PAIRS = [
  ["text_model", "text_model_custom"],
  ["image_model", "image_model_custom"],
  ["video_model", "video_model_custom"],
];

const RULES = {
  DraftbenchConfig(node, hidden, get) {
    for (const [combo, custom] of MODEL_COMBO_PAIRS) {
      if (String(get(combo) || "") !== CUSTOM_MODEL) hidden.add(custom);
    }
  },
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
    // v2.11.0：接上「宽高比·版式框」就由版式框定比例，下拉框收起来免得两处打架
    if (inputConnected(node, "layout_ratio")) hidden.add("size");
    // v2.14.0：分辨率也接了画幅节点，面板上的数值收起来
    if (inputConnected(node, "resolution_in")) hidden.add("resolution");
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

    // v2.14.0：接了「CaiZidong视觉工场 画幅」，比例与清晰度都以它为准，对应下拉收起来
    if (inputConnected(node, "aspect_in")) hidden.add("aspect");
    if (inputConnected(node, "size_in")) hidden.add("size");
  },
  DraftbenchLayout(node, hidden, get) {
    // v2.11.0：画布形状完全由「画布比例」决定。原生 BOUNDING_BOXES 编辑器是去读节点上
    // 名为 width / height 的两个控件来定画布的，所以这里按比例把像素写进去，再把两个框藏掉。
    const pair = RATIO_PAIRS[String(get("size") || "")];
    if (!pair) return; // 认不出的老值就别动，好歹让人能用

    // 编辑器自己也会往 node.widgets 里塞同名控件，第一次抓到就记住，之后一直用这两个引用
    if (!node.__dbCanvasW || !node.__dbCanvasH) {
      node.__dbCanvasW = findWidget(node, "width");
      node.__dbCanvasH = findWidget(node, "height");
    }
    const wWidget = node.__dbCanvasW;
    const hWidget = node.__dbCanvasH;
    if (!wWidget || !hWidget) return;

    const [pxW, pxH] = ratioPixels(pair[0], pair[1]);
    // 写值会触发 onWidgetChanged（再进到本函数），用旗标挡一下；一定要 finally 复位，
    // 否则一旦写值抛异常，旗标永远为 true，整个节点的显隐同步都会静默失效
    node.__draftbenchSyncing = true;
    try {
      writeCanvasPixels(node, wWidget, pxW);
      writeCanvasPixels(node, hWidget, pxH);
    } finally {
      node.__draftbenchSyncing = false;
    }

    hidden.add("width");
    hidden.add("height");
  },
};

// 版式框画布：长边固定 1024，短边按比例取 16 的倍数（与后端 resolve_size 的口径一致）
const CANVAS_LONG_SIDE = 1024;
const RATIO_PAIRS = {
  "1:1": [1, 1], "3:4": [3, 4], "9:16": [9, 16], "9:21": [9, 21],
  "4:3": [4, 3], "16:9": [16, 9], "21:9": [21, 9],
};

function ratioPixels(rw, rh) {
  const snap = (a, b) => Math.max(64, Math.round((CANVAS_LONG_SIDE * a) / b / 16) * 16);
  return [rw >= rh ? CANVAS_LONG_SIDE : snap(rw, rh), rh >= rw ? CANVAS_LONG_SIDE : snap(rh, rw)];
}

// 改控件值。Nodes 2.0 里控件值存在 widget store 的状态对象上，必须先绑定再写，
// 否则写的是游离副本：画面上看不出变化，编辑器也读不到新的画布尺寸。
function writeCanvasPixels(node, widget, value) {
  value = Math.round(value);
  if (Number(widget.value) === value) return true;

  pushWidgetVisibility(node, widget);
  let ok = false;
  try {
    widget.value = value;
    ok = Number(widget.value) === value;
  } catch (error) {
    /* 个别版本 setter 会抛，退回直接写内部状态 */
  }
  if (!ok) {
    try {
      if (widget._state) widget._state.value = value;
      ok = Number(widget.value) === value;
    } catch (error) {
      ok = false;
    }
  }
  if (!ok) console.warn(`[CaiZidong视觉工场] 画布像素写不进「${widget.name}」，当前仍是 ${widget.value}`);
  node.setDirtyCanvas?.(true, true);
  return ok;
}

// ---------------------------------------------------------------- 工具
function findWidget(node, name) {
  return node.widgets?.find((w) => w.name === name);
}

function setHidden(node, widget, hidden) {
  if (!widget) return;
  // 记的标记和控件实际状态都得对得上才算「已经处理过」：控件被框架重新注册时会自己改回去
  if (widget.__draftbenchHidden === hidden && !!widget.hidden === !!hidden) return;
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
  // Nodes 2.0 的坑：控件每次重新注册（setNodeId → registerWidget）都会从原始 options 重新
  // 推导一遍可见性，而 widget.options 是个 Proxy（hidden 读的是 visibility 而不是原对象）。
  // 只写 Proxy 的话，派生出来的必然是 false，隐藏会被自己那次注册又推回去。原始对象上也写一份。
  try {
    if (widget._rawOptions) widget._rawOptions.hidden = hidden;
  } catch (e) {
    /* 内部属性不一定可写，失败就算了 */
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
    console.warn("[CaiZidong视觉工场] 同步控件可见性失败", error);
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

function applyLabels(node, labels) {
  if (!node.widgets) return;
  if (!labels) return;
  for (const widget of node.widgets) {
    const label = labels[widget.name];
    if (label) widget.label = label;
  }
  // 纯接入点（forceInput）没有控件，名字直接写在接点标签上
  for (const input of node.inputs || []) {
    const label = labels[input.name];
    if (label) input.label = label;
  }
}

// ---------------------------------------------------------------- 核心
function applyVisibility(node) {
  const type = node.type || node.comfyClass;
  if (!type || !type.startsWith(PREFIX) || !node.widgets) return;
  // 版式框按比例回写 width / height 时会触发 onWidgetChanged，这里挡一下避免自我递归
  if (node.__draftbenchSyncing) return;

  const get = (name) => findWidget(node, name)?.value;
  const advOn = !!get("advanced");

  const hidden = new Set();
  const forceShow = new Set();
  const rule = RULES[type];
  if (rule) {
    try {
      rule(node, hidden, get, forceShow);
    } catch (e) {
      console.warn("[CaiZidong视觉工场] 规则执行异常", e);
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
    console.warn("[CaiZidong视觉工场] 动态接入点处理失败", e);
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
      console.info(`[CaiZidong视觉工场] 控件 ${widget.name} 的旧值已失效，重置为 ${values[0]}`);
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
  console.info("[CaiZidong视觉工场] 已给老工作流补上「提示词框数量」= 2");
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
      console.info(`[CaiZidong视觉工场] 已对齐 seed 后面的「生成后控制」值（${next}），控件不会再整体错位`);
    }
  }

  const gap = values.length - node.widgets.length;
  if (gap === 0) return null;
  if (typeof values[index] !== "string") return null;

  // 多一格：v1.5.6 存的工作流，旧控件还在，宽度/高度已追加 → 摘掉旧那一格
  if (gap === 1) {
    const raw = values.splice(index, 1)[0];
    console.info("[CaiZidong视觉工场] 已移除旧「自定义尺寸」控件占用的那格值，控件值不会错位");
    return raw;
  }

  // 少一格：v1.5.5 及更早存的工作流，有旧控件、没有宽/高 → 换成宽/高两格
  if (gap === -1) {
    const raw = values.splice(index, 1)[0];
    values.push(0, 0);
    console.info("[CaiZidong视觉工场] 旧工作流缺「自定义宽 / 自定义高」，已补默认值 0");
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
      console.info(`[CaiZidong视觉工场] 控件 ${widget.name} 里存着控制词 ${value}（旧版本错位留下的），已清空`);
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
    `[CaiZidong视觉工场] 旧的自定义尺寸 ${match[0]} 已拆成 宽 ${width.value} / 高 ${height.value}`,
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
  console.info(`[CaiZidong视觉工场] 已按 Key名称「${widget.value}」把接口地址同步为 ${entry.base_url}`);
}

// v2.13.0：官方「边界框」编辑器会把接进来的底图 drawImage(图, 0, 0, 宽, 高) 直接铺满，
// 比例不一致就拉变形（它没有适配方式这个概念）。这里在 2D 上下文的 drawImage 上挂一层：
// 只有被认成「CaiZidong视觉工场版式框编辑器画布」的 canvas 才改画法，别的画布一律原样透传。
var tagEditorCanvases = () => {
  const shells = document.querySelectorAll('[data-testid="node-widget"]');
  for (const shell of shells) {
    if (String(shell.getAttribute("data-widget-name") || "") !== "editor_state") continue;
    const host = shell.closest("[data-widgets-grid-node-id]");
    const canvas = shell.querySelector("canvas");
    if (!host || !canvas) continue;
    const id = String(host.getAttribute("data-widgets-grid-node-id") || "");
    const node = (app.graph?._nodes || []).find(
      (n) => String(n?.id) === id && (n.comfyClass || n.type) === "DraftbenchLayout",
    );
    if (!node) continue;
    const mode = String(findWidget(node, "bg_fit")?.value || "裁剪");
    if (canvas.dataset.dbFit !== mode) {
      canvas.dataset.dbFit = mode;
      nudgeEditorRedraw(canvas);
      node.setDirtyCanvas?.(true, true);
    }
  }
};

// 官方编辑器只在「画布尺寸变了」或指针挪动时才重画（它盯着元素尺寸和宽高控件），
// 单纯改个下拉它不知道。这里让它自己抖一下：把外层宽度临时收 1px，下一帧再还原，
// 尺寸观察器被触发 → 它就会按新的适配方式重画一遍。
var nudgeEditorRedraw = (canvas) => {
  const box = canvas.parentElement;
  if (!box) return;
  try {
    const prev = box.style.width;
    box.style.width = "calc(100% - 2px)";
    // 必须留出真一帧让尺寸观察器跑完，同帧改回去它看不到
    setTimeout(() => {
      box.style.width = prev || "";
    }, 60);
  } catch (error) {
    /* 静默 */
  }
};

var installDrawImageHook = () => {
  if (CanvasRenderingContext2D.prototype.__dbPatched) return;
  const proto = CanvasRenderingContext2D.prototype;
  const original = proto.drawImage;
  proto.drawImage = function (image, ...rest) {
    // 只接管官方的「整张铺满」调用：drawImage(img, 0, 0, w, h)
    const mode = this.canvas?.dataset?.dbFit;
    if (mode && mode !== "拉伸" && rest.length === 4 && rest[0] === 0 && rest[1] === 0) {
      const [dx, dy, dw, dh] = rest;
      const iw = image?.naturalWidth || image?.width || 0;
      const ih = image?.naturalHeight || image?.height || 0;
      if (iw > 0 && ih > 0 && dw > 0 && dh > 0) {
        const scale = mode === "留白" ? Math.min(dw / iw, dh / ih) : Math.max(dw / iw, dh / ih);
        const sw = Math.min(iw, dw / scale);
        const sh = Math.min(ih, dh / scale);
        const sx = (iw - sw) / 2;
        const sy = (ih - sh) / 2;
        if (mode === "留白" && this.canvas) {
          // 留白那档不裁图：先把整块画布铺黑，再把整张图等比贴中间
          this.fillStyle = "#000";
          this.fillRect(dx, dy, dw, dh);
          return original.call(this, image, dx + (dw - sw * scale) / 2, dy + (dh - sh * scale) / 2, sw * scale, sh * scale);
        }
        return original.call(this, image, sx, sy, Math.max(1, sw), Math.max(1, sh), dx, dy, dw, dh);
      }
    }
    return original.call(this, image, ...rest);
  };
  proto.__dbPatched = true;
};

var startCanvasWatchdog = () => {
  if (window.__draftbenchWatchdog) return;
  // v2.11.2：这个版本的下拉框改值不会走到节点的 onWidgetChanged（事件层靠不住），
  // 加一个 500ms 的轻量巡检兜底：比例对应的像素对不上，或者该藏的控件还露着，就立刻同步一次。
  window.__draftbenchWatchdog = setInterval(() => {
    const nodes = app.graph?._nodes || app.graph?.nodes || [];
    for (const node of nodes) {
      const type = node?.type;
      if (!type || !type.startsWith(PREFIX)) continue;
      try {
        if (type === "DraftbenchConfig") {
          // v2.16.0：模型下拉切到 / 切离「自定义…」时，手填框要立刻跟着露 / 收
          for (const [combo, custom] of MODEL_COMBO_PAIRS) {
            const comboWidget = findWidget(node, combo);
            const customWidget = findWidget(node, custom);
            if (!comboWidget || !customWidget) continue;
            const wantHidden = String(comboWidget.value || "") !== CUSTOM_MODEL;
            if (!!customWidget.hidden !== wantHidden) {
              applyVisibility(node);
              break;
            }
          }
        } else if (type === "DraftbenchLayout") {
          const pair = RATIO_PAIRS[String(findWidget(node, "size")?.value || "")];
          if (!pair) continue;
          const [wantW, wantH] = ratioPixels(pair[0], pair[1]);
          const wW = node.__dbCanvasW || findWidget(node, "width");
          const hW = node.__dbCanvasH || findWidget(node, "height");
          if (!wW || !hW) continue;
          const drifted = Number(wW.value) !== wantW || Number(hW.value) !== wantH;
          const exposed = !wW.hidden || !hW.hidden;
          if (drifted || exposed) applyVisibility(node);
        } else if (type === "DraftbenchImage") {
          const sizeWidget = findWidget(node, "size");
          const resWidget = findWidget(node, "resolution");
          const sizeBound = inputConnected(node, "layout_ratio");
          const resBound = inputConnected(node, "resolution_in");
          if ((sizeWidget && !sizeWidget.hidden && sizeBound) || (resWidget && !resWidget.hidden && resBound)) {
            applyVisibility(node);
          }
        } else if (type === "DraftbenchVideo") {
          // v2.14.0：画幅节点接上后，宽高比 / 分辨率下拉该收起来
          const aspectWidget = findWidget(node, "aspect");
          const sizeWidget = findWidget(node, "size");
          const aspectBound = inputConnected(node, "aspect_in");
          const sizeBound = inputConnected(node, "size_in");
          if ((aspectWidget && !aspectWidget.hidden && aspectBound) || (sizeWidget && !sizeWidget.hidden && sizeBound)) {
            applyVisibility(node);
          }
        }
      } catch (error) {
        /* 静默：巡检不能影响画布操作 */
      }
    }
    try {
      tagEditorCanvases();
    } catch (error) {
      /* 静默：认画布失败不影响画框 */
    }
  }, 500);
};

app.registerExtension({
  name: "Draftbench.Layout",

  setup() {
    installDrawImageHook();
    startCanvasWatchdog();
  },

  async beforeRegisterNodeDef(nodeType, nodeData) {
    const type = nodeData?.name;
    if (!type || !type.startsWith(PREFIX)) return;

    const labels = LABELS[type];
    const groups = SOCKET_GROUPS[type];

    const refresh = (node, withLabels) => {
      if (withLabels) applyLabels(node, labels);
      migrateEnums(node);
      sanitizeWidgets(node);
      if (groups) syncMediaSockets(node, groups);
      applyVisibility(node);
      // Nodes 2.0 会在节点挂载后自己再注册一遍控件（从 options 重新推导可见性），
      // 这一遍可能把刚藏好的控件又放出来。挂载完成后补一次，让最终状态是对的。
      setTimeout(() => {
        try {
          applyVisibility(node);
        } catch (e) {
          /* 静默 */
        }
      }, 400);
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
          console.warn("[CaiZidong视觉工场] 初始化面板失败", e);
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
        console.warn("[CaiZidong视觉工场] 旧控件值修复失败", e);
      }
      try {
        insertPromptCountValue(this, info);
      } catch (e) {
        console.warn("[CaiZidong视觉工场] 提示词框数量补值失败", e);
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
              content: "刷新 Key 名称列表（CaiZidong视觉工场）",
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

// 这个版本的前端有时在扩展注册之后才跑完 setup，挂不上就整段不生效；
// 所以再在模块加载结束时自己补一次（两个函数都有「已装过」保护，重复调用无害）。
setTimeout(() => {
  try {
    installDrawImageHook();
    startCanvasWatchdog();
  } catch (e) {
    console.warn("[CaiZidong视觉工场] 编辑器兜底初始化失败", e);
  }
}, 0);