"""RunningHub 模型内置清单。

来历：这张表是从「握日映画Studio」里已经跑通的 RunningHub 接入点原样搬过来的
（`server/providers/runninghub.js` 的请求规则 + `providers/caps.js` 的实测能力表），
不是照文档猜的。每个模型的接口路径、请求体字段名、可达档位都按那边实际发送的写。

三套接口，别混：
    模型 API：POST {base}/openapi/v2{path}   → { taskId }
    查 结 果：POST {base}/openapi/v2/query   { taskId } → results[].url
    大 模 型：POST {LLM_BASE}/chat/completions（OpenAI 兼容，直接回文本，没有 taskId）
{base} 是站点主域（https://www.runninghub.ai 或 https://www.runninghub.cn，两站任务接口
一模一样，19 个模型路径都实测存在）；LLM 是每站各一台（llm.runninghub.ai / llm.runninghub.cn），
主站上并没有 /chat/completions，往那里发会拿到 401（看着像密钥错，其实是路径不存在）。
两站的大模型清单不同：.ai 90 个、.cn 31 个，所以文本条目带 `sites` 标注。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .rh_site import SITES, llm_base, main_base, site_label

# 兼容旧引用：这两个常量就是 .ai 站的两个地址
RH_BASE_URL = SITES["ai"]["main"]
RH_LLM_BASE_URL = SITES["ai"]["llm"]


def base_for(entry: Dict[str, Any], site: str = "ai") -> str:
    """这个模型在指定站点该打到哪个地址：文本走 llm 域名，其余走主站 openapi/v2。"""
    return llm_base(site) if entry.get("kind") == "text" else main_base(site)


def text_site_warning(entry: Dict[str, Any], site: str) -> str:
    """文本模型在目标站点不存在时给一句提醒；没问题返回空串。

    .ai 有 90 个大模型、.cn 只有 31 个，清单不通用（实测 2026-12-19）。
    """
    if entry.get("kind") != "text":
        return ""
    allowed = entry.get("sites") or ["ai", "cn"]
    if site in allowed:
        return ""
    has = [
        m["model"] for m in RH_MODELS
        if m.get("kind") == "text" and site in (m.get("sites") or ["ai", "cn"])
    ]
    hint = "、".join(has) if has else "（清单里暂无该站的文本模型）"
    return (
        f"「{entry['label']}」（{entry['model']}）只在 {site_label('ai')} 有，"
        f"{site_label(site)} 的大模型清单里没有它——直接跑会 404。"
        f"{site_label(site)} 可用的文本模型：{hint}（该站完整清单：{llm_base(site)}/models）"
    )

KIND_LABELS = {"image": "图像", "video": "视频", "audio": "音频", "text": "文本"}

# 图像档位：RunningHub 自己按档位算像素，所以滑块给 1K / 2K / 4K
_IMG_RATIOS = ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9"]
# 走 aspectRatio 字符串的一族，21:9 上游不认
_IMG_RATIOS_NO_219 = ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"]

_REF_HINT = "参考图要公网地址：本机没配云存储就用「上传·媒体转地址」先换 URL"

RH_MODELS: List[Dict[str, Any]] = [
    # ---------------- 图像 ----------------
    {
        "model": "rh-gpt-image-2.0-t2i",
        "label": "GPT Image 2.0 文生图",
        "kind": "image",
        "path": "/rhart-image-g-2/text-to-image",
        "body": {"prompt": "<提示词>", "aspectRatio": "<画幅>", "resolution": "<1k|2k|4k>"},
        "ratios": _IMG_RATIOS, "res": ["1k", "2k", "4k"], "bg": ["auto", "keep"],
        "note": "1K / 2K / 4K 都通，像素上限约 16.7M（4K 方图实测可出）",
    },
    {
        "model": "rh-gpt-image-2.0-i2i",
        "label": "GPT Image 2.0 图生图",
        "kind": "image",
        "path": "/rhart-image-g-2/image-to-image",
        "body": {"prompt": "<提示词>", "aspectRatio": "<画幅>", "resolution": "<1k|2k|4k>",
                 "imageUrls": ["<参考图 URL>"]},
        "ratios": _IMG_RATIOS, "res": ["1k", "2k", "4k"], "bg": ["auto", "keep"],
        "note": "必须带 imageUrls；" + _REF_HINT,
    },
    {
        "model": "rh-gpt-image-2.5-sunburst-t2i",
        "label": "GPT Image 2.5 Sunburst 文生图",
        "kind": "image",
        "path": "/rhart-image-g-2.5/sunburst/text-to-image",
        "body": {"prompt": "<提示词>", "aspectRatio": "<画幅>", "resolution": "<1k|2k|4k>"},
        "ratios": _IMG_RATIOS, "res": ["1k", "2k", "4k"], "bg": ["auto", "keep"],
        "note": "和 2.0 同一套字段；2.5 的细节更足，慢一点",
    },
    {
        "model": "rh-gpt-image-2.5-sunburst-i2i",
        "label": "GPT Image 2.5 Sunburst 图生图",
        "kind": "image",
        "path": "/rhart-image-g-2.5/sunburst/image-to-image",
        "body": {"prompt": "<提示词>", "aspectRatio": "<画幅>", "resolution": "<1k|2k|4k>",
                 "imageUrls": ["<参考图 URL>"]},
        "ratios": _IMG_RATIOS, "res": ["1k", "2k", "4k"], "bg": ["auto", "keep"],
        "note": "必须带 imageUrls；" + _REF_HINT,
    },
    {
        "model": "rh-gpt-image-2.6-sunburst-t2i",
        "label": "GPT Image 2.6 Sunburst 文生图",
        "kind": "image",
        "path": "/rhart-image-g-2.6/sunburst/text-to-image",
        "body": {"prompt": "<提示词>", "size": "<1024x1024 这种像素>", "outputFormat": "png"},
        "ratios": _IMG_RATIOS, "res": ["1k", "2k", "4k"], "bg": ["auto", "keep"],
        "note": "2.6 这一代不要 aspectRatio / resolution，直接给像素 size",
    },
    {
        "model": "rh-gpt-image-2.6-sunburst-i2i",
        "label": "GPT Image 2.6 Sunburst 图生图",
        "kind": "image",
        "path": "/rhart-image-g-2.6/sunburst/image-to-image",
        "body": {"prompt": "<提示词>", "size": "<1024x1024 这种像素>", "outputFormat": "png",
                 "imageUrls": ["<参考图 URL>"]},
        "ratios": _IMG_RATIOS, "res": ["1k", "2k", "4k"], "bg": ["auto", "keep"],
        "note": "像素 size + imageUrls；" + _REF_HINT,
    },
    {
        "model": "rh-youchuan-v8.1",
        "label": "悠船 v8.1 文生图",
        "kind": "image",
        "path": "/youchuan/text-to-image-v81",
        "body": {"prompt": "<提示词>", "aspectRatio": "<画幅>", "hd": True,
                 "imageUrl": "<可选：垫图 URL>", "iw": 1},
        "ratios": _IMG_RATIOS_NO_219, "res": ["1k", "2k"], "bg": ["auto", "keep"],
        "note": "这一族用 hd 布尔管清晰度（2K/4K 都算高清），只有 v8.1 认 hd；最多 2K",
    },
    {
        "model": "rh-youchuan-v7",
        "label": "悠船 v7 文生图",
        "kind": "image",
        "path": "/youchuan/text-to-image-v7",
        "body": {"prompt": "<提示词>", "aspectRatio": "<画幅>"},
        "ratios": _IMG_RATIOS_NO_219, "res": ["1k"], "bg": ["auto", "keep"],
        "note": "v7 传 hd 会被上游 1007 拒（参数 hd 不被支持），只出 1K，所以这里不带 hd",
    },
    {
        "model": "rh-youchuan-niji7",
        "label": "悠船 Niji7 文生图",
        "kind": "image",
        "path": "/youchuan/text-to-image-niji7",
        "body": {"prompt": "<提示词>", "aspectRatio": "<画幅>"},
        "ratios": _IMG_RATIOS_NO_219, "res": ["1k"], "bg": ["auto", "keep"],
        "note": "Niji 偏二次元；同样不认 hd，只出 1K",
    },
    {
        "model": "rh-seedream-v5.5-t2i",
        "label": "Seedream 5.5 文生图",
        "kind": "image",
        "path": "/seedream-v5.5/text-to-image",
        "body": {"prompt": "<提示词>", "width": 2048, "height": 2048,
                 "resolution": "<1K|1.5K|2K>", "outputFormat": "png", "background": "<auto|keep|transparent>"},
        "ratios": _IMG_RATIOS, "res": ["1k", "2k"], "bg": ["auto", "keep", "transparent"],
        "note": "给像素宽高 + 档位（注意档位是大写 1K/1.5K/2K）；这一族能出透明底。watermark 别传，上游校验自相矛盾",
    },
    {
        "model": "rh-seedream-v5.5-i2i",
        "label": "Seedream 5.5 图生图",
        "kind": "image",
        "path": "/seedream-v5.5/image-to-image",
        "body": {"prompt": "<提示词>", "width": 2048, "height": 2048,
                 "resolution": "<1K|1.5K|2K>", "outputFormat": "png",
                 "background": "<auto|keep|transparent>", "imageUrls": ["<参考图 URL>"]},
        "ratios": _IMG_RATIOS, "res": ["1k", "2k"], "bg": ["auto", "keep", "transparent"],
        "note": "最多 10 张参考图；" + _REF_HINT,
    },
    # ---------------- 视频 ----------------
    {
        "model": "rh-hailuo-h3-t2v",
        "label": "MiniMax-H3 文生视频",
        "kind": "video",
        "path": "/minimax/hailuo-h3/text-to-video",
        "body": {"prompt": "<提示词>", "resolution": "<2K|768P>", "duration": 5,
                 "ratio": "<画幅>", "generate_audio": True},
        "ratios": _IMG_RATIOS, "res": ["768p", "2k"], "dur": [5, 15], "audio": True,
        "note": "H3 原生只有 768P 和 2K 两档（2K 是默认），没有 1080P / 4K；时长 5–15 秒",
    },
    {
        "model": "rh-hailuo-h3-i2v",
        "label": "MiniMax-H3 图生视频",
        "kind": "video",
        "path": "/minimax/hailuo-h3/image-to-video",
        "body": {"prompt": "<提示词>", "resolution": "<2K|768P>", "duration": 5,
                 "firstFrameUrl": "<首帧 URL>", "lastFrameUrl": "<可选：尾帧 URL>", "generate_audio": True},
        "ratios": _IMG_RATIOS, "res": ["768p", "2k"], "dur": [5, 15], "audio": True,
        "note": "首帧必填；这条不带 ratio（比例由首帧决定）。" + _REF_HINT,
    },
    {
        "model": "rh-hailuo-h3-ref2v",
        "label": "MiniMax-H3 参考生视频",
        "kind": "video",
        "path": "/minimax/hailuo-h3/multimodal-to-video",
        "body": {"prompt": "<提示词>", "resolution": "<2K|768P>", "duration": 5, "ratio": "<画幅>",
                 "imageUrls": ["<参考图 URL>"], "audioUrls": ["<参考音频 URL>"], "generate_audio": True},
        "ratios": _IMG_RATIOS, "res": ["768p", "2k"], "dur": [5, 15], "audio": True,
        "note": "可同时接图 + 音频当参考。" + _REF_HINT,
    },
    {
        "model": "rh-happywan-std-t2v",
        "label": "万相 3.0 文生视频",
        "kind": "video",
        "path": "/alibaba/happywan-standard/text-to-video",
        "body": {"prompt": "<提示词>", "resolution": "<480p|720p|1080p>", "duration": 5,
                 "aspectRatio": "<画幅>", "audio": True, "outputFormat": "mp4"},
        "ratios": _IMG_RATIOS, "res": ["480p", "720p", "1080p"], "dur": [5, 45], "audio": True,
        "note": "万相 3.0 字段名和 H3 不一样：比例叫 aspectRatio、有声开关叫 audio；单次 5–45 秒",
    },
    {
        "model": "rh-happywan-std-i2v",
        "label": "万相 3.0 图生视频",
        "kind": "video",
        "path": "/alibaba/happywan-standard/image-to-video",
        "body": {"prompt": "<提示词>", "resolution": "<480p|720p|1080p>", "duration": 5,
                 "firstFrameUrl": "<首帧 URL>", "lastFrameUrl": "<可选：尾帧 URL>",
                 "audio": True, "outputFormat": "mp4"},
        "ratios": _IMG_RATIOS, "res": ["480p", "720p", "1080p"], "dur": [5, 45], "audio": True,
        "note": "首帧必填，可加尾帧。" + _REF_HINT,
    },
    {
        "model": "rh-happywan-std-ref2v",
        "label": "万相 3.0 参考生视频",
        "kind": "video",
        "path": "/alibaba/happywan-standard/reference-to-video",
        "body": {"prompt": "<提示词>", "resolution": "<480p|720p|1080p>", "duration": 5,
                 "imageUrls": ["<参考图 URL>"], "audioUrls": ["<参考音频 URL>"],
                 "audio": True, "outputFormat": "mp4"},
        "ratios": _IMG_RATIOS, "res": ["480p", "720p", "1080p"], "dur": [5, 45], "audio": True,
        "note": "多图 + 参考音频一起喂。" + _REF_HINT,
    },
    # ---------------- 音频 ----------------
    {
        "model": "rh-doubao-tts-2.0",
        "label": "Doubao 语音合成 2.0",
        "kind": "audio",
        "path": "/bytedance/doubao-seed-tts-2.0",
        "body": {"text": "<要朗读的文字>", "speaker": "zh_male_shaonianzixin_uranus_bigtts",
                 "format": "mp3", "sampleRate": 24000, "speechRate": 0},
        "note": "speaker 用豆包那套 id（xxx_bigtts）；结果是一条 mp3 的 url",
    },
    {
        "model": "rh-suno-custom-v5",
        "label": "Suno 自定义歌曲 v5",
        "kind": "audio",
        "path": "/rhart-audio/suno-v5/custom",
        "body": {"title": "<歌名，必填>", "prompt": "<歌词，必填>", "tags": "<风格，必填>"},
        "note": "三项都必填；一单固定出 2 首（各 40 秒上下）+ 2 张封面，results 里混着 mp3 和 jpg，按后缀挑",
    },
    # ---------------- 文本（OpenAI 兼容，没有 openapi 路径） ----------------
    {
        "model": "openai/gpt-6.2-sol-saver",
        "label": "GPT 6.2 Sol Saver",
        "kind": "text",
        "path": "",
        # .cn 的 31 个大模型里没有它（实测）
        "sites": ["ai"],
        "body": {"model": "openai/gpt-6.2-sol-saver", "messages": [{"role": "user", "content": "<提示词>"}]},
        "note": "文本模型走 llm.runninghub.ai 的 /v1/chat/completions（OpenAI 兼容），不在主站上",
    },
    {
        "model": "deepseek/deepseek-v4.1-flash",
        "label": "DeepSeek v4.1 Flash",
        "kind": "text",
        "path": "",
        "sites": ["ai", "cn"],
        "body": {"model": "deepseek/deepseek-v4.1-flash", "messages": [{"role": "user", "content": "<提示词>"}]},
        "note": "文本模型走 llm.runninghub.ai 的 /v1/chat/completions",
    },
    {
        "model": "google/gemini-3.5-flash",
        "label": "Gemini 3.5 Flash",
        "kind": "text",
        "path": "",
        # .cn 没有它（实测）
        "sites": ["ai"],
        "body": {"model": "google/gemini-3.5-flash", "messages": [{"role": "user", "content": "<提示词>"}]},
        "note": "文本模型走 llm.runninghub.ai 的 /v1/chat/completions",
    },
    {
        "model": "qwen/qwen4-35b-a3b",
        "label": "Qwen4 35B A3B",
        "kind": "text",
        "path": "",
        "sites": ["ai", "cn"],
        "body": {"model": "qwen/qwen4-35b-a3b", "messages": [{"role": "user", "content": "<提示词>"}]},
        "note": "文本模型走 llm.runninghub.ai 的 /v1/chat/completions",
    },
]

_BY_MODEL = {m["model"]: m for m in RH_MODELS}


def choice_options(kind: str = "") -> List[str]:
    """下拉候选：类型｜名字 · 模型名（带模型名是为了重名也能分辨）。

    v2.26.0：传 kind 只给这一类的候选（RH 配置节点按四类各给一个下拉）。
    """
    out = []
    for m in RH_MODELS:
        if kind and m.get("kind") != kind:
            continue
        out.append(f"{KIND_LABELS.get(m['kind'], m['kind'])}｜{m['label']} · {m['model']}")
    return out


def resolve(choice: str) -> Dict[str, Any]:
    """把下拉选项（或直接写模型名）解析回清单条目，认不出来就抛带候选的错误。"""
    text = str(choice or "").strip()
    if not text:
        raise ValueError("没选模型：先在节点上挑一个 RunningHub 模型")
    if text in _BY_MODEL:
        return _BY_MODEL[text]
    for m in RH_MODELS:
        if text == f"{KIND_LABELS.get(m['kind'], m['kind'])}｜{m['label']} · {m['model']}":
            return m
    tail = text.split(" · ")[-1].strip()
    if tail in _BY_MODEL:
        return _BY_MODEL[tail]
    raise ValueError(
        f"认不出这个模型「{text}」。可选：\n  " + "\n  ".join(choice_options())
    )


def template_json(entry: Dict[str, Any], base_url: str = "") -> str:
    """把该模型的接口 / 请求体 / 轮询方式摊成一段 JSON，直接照着发就能调通。"""
    import json

    base = (base_url or base_for(entry)).rstrip("/")
    path = entry.get("path") or ""
    payload: Dict[str, Any] = {
        "模型": entry["model"],
        "类型": KIND_LABELS.get(entry["kind"], entry["kind"]),
    }
    if path:
        payload["提交"] = f"POST {base}/openapi/v2{path}"
        payload["请求头"] = {"Authorization": "Bearer <密钥>", "Content-Type": "application/json"}
    else:
        payload["提交"] = f"POST {base}/chat/completions（OpenAI 兼容）"
        payload["请求头"] = {"Authorization": "Bearer <密钥>", "Content-Type": "application/json"}
    payload["请求体"] = entry["body"]
    if path:
        payload["轮询"] = f"POST {base}/openapi/v2/query  {{\"taskId\": \"<提交时返回的 taskId>\"}}"
        payload["取结果"] = "轮询到 status=SUCCESS 后从 results[].url 取文件；FAILED 看 failedReason.reason"
    if entry.get("ratios"):
        payload["可达画幅"] = entry["ratios"]
    if entry.get("res"):
        payload["可达档位"] = entry["res"]
    if entry.get("dur"):
        payload["时长区间"] = entry["dur"]
    if entry.get("audio") is not None:
        payload["原生音频"] = bool(entry["audio"])
    if entry.get("bg"):
        payload["背景选项"] = entry["bg"]
    if entry.get("note"):
        payload["备注"] = entry["note"]
    return json.dumps(payload, ensure_ascii=False, indent=2)


def find(model: str) -> Optional[Dict[str, Any]]:
    return _BY_MODEL.get(str(model or "").strip())
