"""RunningHub 的任务式调用：提交 → 轮询 → 取结果。

和 OpenAI 兼容网关不一样的地方：
    · 提交走 POST {base}/openapi/v2{path}，返回的是 taskId，不是结果；
    · 结果要 POST {base}/openapi/v2/query {taskId} 反复问，SUCCESS 才有文件；
    · 文件放在 results[].url（图 / 视频 / 音频都是这个形状）。
所以图像 / 视频节点识别到配置对象来自「RH 配置」时，走这里的三个函数，
而不是原来那套 /images/generations、/videos/generations。
"""

from __future__ import annotations

import copy
import time
from typing import Any, Dict, List, Optional

from .http_api import APIError, request_json, log

RH_PREFIX = "/openapi/v2"
DEFAULT_POLL = 3          # 秒；RunningHub 先排队再跑，3 秒问一次够了
DEFAULT_MAX_WAIT = 900    # 15 分钟，视频不够时由调用方传更大的值


def is_rh(cfg) -> bool:
    """这个配置对象是不是来自「RH 配置」节点。"""
    return str(getattr(cfg, "protocol", "") or "").strip().lower() == "runninghub"


def rh_path(cfg, kind: str = "") -> str:
    """拿配置里记的 RunningHub 接口路径（形如 /minimax/hailuo-h3/image-to-video）。

    v2.26.0：RH 配置能一次挂四类模型，传 kind 就取那一类的路径。
    """
    if kind:
        target = (getattr(cfg, "rh_targets", None) or {}).get(kind)
        if target and target.get("path"):
            return str(target["path"]).strip()
    return str(getattr(cfg, "rh_path", "") or "").strip()


def for_kind(cfg, kind: str):
    """取「这个生成节点该用的那一份配置」：地址 / 路径 / 模型换成同类型那一套。

    RH 配置节点一份配置里挂了文案 / 图像 / 音频 / 视频四类，而文本走 llm 域名、
    其余三类走站点主域，所以消费前要按类型换一次；老工作流没有 rh_targets，
    原样返回。
    """
    target = (getattr(cfg, "rh_targets", None) or {}).get(kind)
    if not target:
        return cfg
    new = copy.copy(cfg)
    new.base_url = target.get("base") or cfg.base_url
    new.rh_path = target.get("path") or ""
    new.rh_model = target.get("model") or ""
    new.rh_kind = kind
    new.models = dict(getattr(cfg, "models", {}) or {})
    new.models[kind] = new.rh_model
    return new


def resolve_for(cfg, kind: str, node_model: str = ""):
    """生成节点入口：先按类型取配置，再让生成节点上写的模型名说了算。

    生成节点写了模型名、且它确实是 RH 清单里同类型的另一个模型，就把接口路径、
    站点地址一起换过去（RunningHub 的模型是「路径即模型」，只改名字不改路径必然跑错）；
    清单里没有的名字不硬换路径，只提示一句。
    """
    from .rh_presets import base_for, find

    base = for_kind(cfg, kind)
    name = str(node_model or "").strip()
    current = str(getattr(base, "rh_model", "") or "").strip()
    if not name or not is_rh(base) or name == current:
        return base
    preset = find(name)
    if preset and preset.get("kind") == kind:
        new = copy.copy(base)
        site = str(getattr(cfg, "rh_site", "") or "ai")
        new.base_url = base_for(preset, site)
        new.rh_path = preset.get("path") or ""
        new.rh_model = preset["model"]
        new.rh_kind = kind
        new.models = dict(getattr(cfg, "models", {}) or {})
        new.models[kind] = preset["model"]
        log(f"模型以生成节点为准：改用「{preset['label']}」（{preset['model']}）")
        return new
    log(f"注意：生成节点写的「{name}」不在 RH 内置清单里，仍按接口路径 {rh_path(base) or '（无）'} 发送")
    return base


def _unwrap(payload: Any) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    data = payload.get("data")
    if isinstance(data, dict) and str(payload.get("code", "")).lower() in ("0", "none", ""):
        return data
    return payload


def _error_text(payload: Dict[str, Any]) -> str:
    fr = payload.get("failedReason") or {}
    if isinstance(fr, dict):
        for key in ("reason", "message", "exception_message"):
            if fr.get(key):
                return str(fr[key])
    for key in ("errorMessage", "msg", "message", "promptTips"):
        if payload.get(key):
            return str(payload[key])
    code = payload.get("errorCode") or payload.get("code")
    return f"上游未说明原因（{code}）" if code else "上游未说明原因"


def submit(session, cfg, path: str, body: Dict[str, Any], timeout: int = 120) -> str:
    """提交一个任务，返回 taskId。"""
    clean = str(path or "").strip()
    if not clean:
        raise RuntimeError(
            "这个配置不是 RunningHub 的模型：去接「CaiZidong视觉工场 RH 配置」，"
            "选好模型后再连过来（它会把这个模型的接口路径一起带过来）"
        )
    if clean.startswith("/openapi/"):
        full = clean
    elif clean.startswith("/"):
        full = RH_PREFIX + clean
    else:
        full = RH_PREFIX + "/" + clean
    url = cfg.url(full)
    log(f"RunningHub 提交 → {url} | model={body.get('model') or getattr(cfg, 'rh_model', '')}")
    resp = _unwrap(request_json(session, cfg, "POST", url, body, headers=None))
    task_id = str(resp.get("taskId") or resp.get("task_id") or "").strip()
    if not task_id:
        raise RuntimeError(f"RunningHub 没有返回 taskId：{_error_text(resp)}")
    return task_id


def poll_once(session, cfg, task_id: str) -> Dict[str, Any]:
    """问一次任务状态。"""
    url = cfg.url(RH_PREFIX + "/query")
    return _unwrap(request_json(session, cfg, "POST", url, {"taskId": str(task_id)}, headers=None))


def run(
    session,
    cfg,
    path: str,
    body: Dict[str, Any],
    poll_interval: float = DEFAULT_POLL,
    max_wait: float = DEFAULT_MAX_WAIT,
    expect: str = "任务",
) -> Dict[str, Any]:
    """提交并等到出结果，返回 {taskId, urls, results, payload}。

    失败会抛中文错误（把上游 failedReason 里的人话带出来）；超时也会抛，
    但错误里带 taskId——用户可以用「续跑」不再花钱地接着等。
    """
    task_id = submit(session, cfg, path, body)
    interval = max(1.0, float(poll_interval or DEFAULT_POLL))
    limit = max(30.0, float(max_wait or DEFAULT_MAX_WAIT))
    started = time.time()
    waited = 0.0
    while True:
        time.sleep(interval)
        waited = time.time() - started
        try:
            state = poll_once(session, cfg, task_id)
        except APIError as exc:
            # 查询偶发 5xx / 429 不该算任务失败，等下一轮再问
            if exc.status and int(exc.status) in (408, 409, 425, 429, 500, 502, 503, 504):
                log(f"RunningHub 查询抖动（HTTP {exc.status}），{int(waited)}s 后再问")
                continue
            raise

        status = str(state.get("status") or "").upper()
        if status == "SUCCESS":
            results = [r for r in (state.get("results") or []) if isinstance(r, dict) and r.get("url")]
            if not results:
                raise RuntimeError(
                    f"RunningHub 任务 {task_id} 成功了但没给文件地址"
                    + (f"：{state.get('promptTips')}" if state.get("promptTips") else "")
                )
            return {
                "taskId": task_id,
                "urls": [str(r["url"]) for r in results],
                "results": results,
                "payload": state,
                "waited": waited,
            }
        if status in ("FAILED", "CANCELED", "CANCELLED"):
            fr = state.get("failedReason") or {}
            node_bit = ""
            if isinstance(fr, dict) and fr.get("node_name"):
                node_bit = f"（卡在应用里的「{fr['node_name']}」节点" + (
                    f" #{fr['node_id']}" if fr.get("node_id") else ""
                ) + "）"
            raise RuntimeError(f"RunningHub {expect}失败：{_error_text(state)}{node_bit}")

        if waited > limit:
            raise RuntimeError(
                f"RunningHub {expect}等了 {int(limit)}s 还没出结果（taskId {task_id}）。"
                "任务可能还在跑：别直接重跑（会再扣一次），把「续跑任务号」填成这个 taskId 接着等即可。"
            )
        log(f"RunningHub 已等待 {int(waited)}s（状态 {status.lower() or '排队'}，上限 {int(limit)}s）")


def pick_urls(results: List[Dict[str, Any]], want: str = "image") -> List[str]:
    """从 results 里挑出想要的类型：image / video / audio。

    上游一次可能同时给图和文本（如 Suno 给 mp3 + 封面 jpg + 参数回显），
    所以按 outputType 和文件后缀一起判断。
    """
    if not results:
        return []
    rule = {
        "image": ("image", ("png", "jpg", "jpeg", "webp")),
        "video": ("video", ("mp4", "mov", "webm")),
        "audio": ("audio", ("mp3", "wav", "m4a", "aac")),
    }.get(want)
    if not rule:
        return [str(r["url"]) for r in results]
    type_word, exts = rule
    out: List[str] = []
    for r in results:
        url = str(r.get("url") or "")
        if not url:
            continue
        kind = str(r.get("outputType") or r.get("type") or "").lower()
        low = url.lower().split("?")[0]
        if type_word in kind or any(low.endswith("." + e) for e in exts):
            out.append(url)
    return out or ([str(r["url"]) for r in results] if want == "image" else [])


def tier_of(resolution: float) -> str:
    """图像分辨率控件（1.0 = 1024px 基准）折成 RunningHub 的档位。"""
    value = float(resolution or 1.0)
    if value <= 1.2:
        return "1k"
    if value <= 1.7:
        return "1.5k"
    if value <= 2.6:
        return "2k"
    return "4k"


def image_body(
    path: str,
    prompt: str,
    ratio: str,
    tier: str,
    size_px: str,
    image_urls: List[str],
    background: str = "",
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """按接口路径把请求体写成这家模型认的样子。

    每一条都对应实测规则（搬自 Studio 的 providers/creative.js）：
        /rhart-image-g-2.6/   → size（像素），不要 aspectRatio / resolution
        /rhart-image-g-2.*    → aspectRatio + resolution
        /seedream-v5.5/       → width + height + 大写的 1K/1.5K/2K
        /youchuan/            → aspectRatio + hd 布尔
        /dola-Seedream/       → width + height + resolution
    """
    low = str(path or "").lower()
    tier = _clamp_tier(low, tier)
    body: Dict[str, Any] = {"prompt": prompt}
    width, height = _split_size(size_px)
    tier_up = tier.upper()

    if "rhart-image-g-2.6" in low:
        body["size"] = size_px or "1024x1024"
        body["outputFormat"] = "png"
        if image_urls:
            body["imageUrls"] = image_urls
    elif "/youchuan/" in low:
        body["aspectRatio"] = ratio
        # v7 / Niji7 只到 1k，多带一个 hd 就会 1007；v8.1 才认它
        if "v81" in low or "v8.1" in low:
            body["hd"] = tier != "1k"
        if image_urls:
            body["imageUrl"] = image_urls[0]
            body["iw"] = 1
    elif "seedream-v5.5" in low:
        body["width"] = width
        body["height"] = height
        # 这一族的档位是大写，且只认 1K / 1.5K / 2K
        body["resolution"] = tier_up if tier_up in ("1K", "1.5K", "2K") else "2K"
        body["outputFormat"] = "png"
        body["background"] = background or "auto"
        if image_urls:
            body["imageUrls"] = image_urls[:10]
    elif "dola-seedream" in low:
        body["width"] = width
        body["height"] = height
        body["resolution"] = tier
        body["outputFormat"] = "png"
        if image_urls:
            body["imageUrls"] = image_urls
    else:
        body["aspectRatio"] = ratio
        body["resolution"] = tier
        if image_urls:
            body["imageUrls"] = image_urls
    if extra:
        body.update({k: v for k, v in extra.items() if v is not None})
    return body


def video_body(
    path: str,
    prompt: str,
    size: str,
    aspect: str,
    duration: int,
    first_frame: str = "",
    last_frame: str = "",
    image_urls: Optional[List[str]] = None,
    audio_urls: Optional[List[str]] = None,
    generate_audio: bool = True,
) -> Dict[str, Any]:
    """视频侧两家写法不同：万相用 aspectRatio + audio，H3 用 ratio + generate_audio。"""
    low = str(path or "").lower()
    hw = "happywan" in low
    body: Dict[str, Any] = {"prompt": prompt}
    if hw:
        want = str(size or "720p").lower()
        if want in ("2k", "4k"):
            want = "1080p"   # 万相标准版最高 1080p，往上选一律按 1080p 发
        body["resolution"] = want if want in ("480p", "720p", "1080p") else "720p"
        body["duration"] = int(max(5, min(45, int(duration or 5))))
        if aspect and aspect != "自定义":
            body["aspectRatio"] = aspect
        body["audio"] = bool(generate_audio)
        body["outputFormat"] = "mp4"
        if first_frame:
            body["firstFrameUrl"] = first_frame
        if last_frame:
            body["lastFrameUrl"] = last_frame
        if image_urls:
            body["imageUrls"] = image_urls[:4]
        if audio_urls:
            body["audioUrls"] = audio_urls[:1]
        return body

    # MiniMax-H3：只有 768P / 2K 两档，时长 5–15 秒
    want = str(size or "1080p").lower()
    body["resolution"] = "768P" if want in ("768p", "480p", "720p") else "2K"
    body["duration"] = int(max(5, min(15, int(duration or 5))))
    is_ref = "multimodal" in low or "reference-to-video" in low
    is_i2v = "image-to-video" in low
    if is_i2v:
        # 图生那条不带 ratio：比例由首帧决定
        if first_frame:
            body["firstFrameUrl"] = first_frame
        if last_frame:
            body["lastFrameUrl"] = last_frame
    else:
        if aspect and aspect != "自定义":
            body["ratio"] = aspect
        if is_ref:
            if image_urls:
                body["imageUrls"] = image_urls[:4]
            if audio_urls:
                body["audioUrls"] = audio_urls[:1]
    body["generate_audio"] = bool(generate_audio)
    return body


def _clamp_tier(low_path: str, tier: str) -> str:
    """按模型的档位上限夹一下，别把一个模型不认的 4k 发上去换 400。"""
    order = ["1k", "1.5k", "2k", "4k"]
    cap = "4k"
    if "seedream-v5.5" in low_path or "/youchuan/" in low_path:
        cap = "2k"      # caps 里这一族最高 2k
    elif "dola-seedream" in low_path:
        cap = "2k"
    if tier not in order:
        return "1k"
    return tier if order.index(tier) <= order.index(cap) else cap


def _split_size(size_px: str) -> tuple[int, int]:
    try:
        w, h = str(size_px or "").lower().split("x")
        return max(64, int(float(w))), max(64, int(float(h)))
    except (ValueError, AttributeError):
        return 1024, 1024
