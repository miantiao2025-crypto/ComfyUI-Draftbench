"""HTTP 客户端：统一超时、重试、代理与错误信息。

依赖 requests（ComfyUI 自带），不引入额外库。
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, Iterable, Optional

import requests

from .config import APIConfig

# 这些状态码值得重试（限流 / 网关抖动 / 服务端临时故障）
_RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}

_PREFIX = "[CaiZidong视觉工场]"


def log(msg: str) -> None:
    print(f"{_PREFIX} {msg}", flush=True)


class APIError(Exception):
    """接口层错误，消息里保留状态码与上游返回体，方便定位。"""

    def __init__(self, message: str, status: Optional[int] = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


def new_session(cfg: APIConfig) -> requests.Session:
    """只配代理，不设默认 Content-Type —— 否则 multipart 的 boundary 会被覆盖。"""
    session = requests.Session()
    if cfg.proxy:
        session.proxies.update({"http": cfg.proxy, "https": cfg.proxy})
    return session


# ---------------------------------------------------------------- 代理兜底
# ComfyUI 启动脚本里可能设了 HTTP(S)_PROXY（例如为了让 ComfyUI-Manager 拉 GitHub），
# 代理客户端一关，requests 就会抛 ProxyError / WinError 10061，整个CaiZidong视觉工场节点全废。
# 这里在「代理是环境变量带来的」前提下自动退回直连，只对这条会话生效。
_PROXY_ENV_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")

_PROXY_HINTS = (
    "10061",                 # WinError 连接被拒
    "refused",
    "unable to connect to proxy",
    "proxyerror",
    "tunnel connection failed",
    "connection aborted",
)


def _env_proxy_on() -> bool:
    return any(os.environ.get(key) for key in _PROXY_ENV_KEYS)


def _looks_like_proxy_failure(exc: Exception) -> bool:
    if isinstance(exc, requests.exceptions.ProxyError):
        return True
    text = str(exc).lower()
    if "proxy" not in text and "10061" not in text and "refused" not in text:
        return False
    return any(hint in text for hint in _PROXY_HINTS)


def _can_fallback(session: requests.Session, cfg: APIConfig) -> bool:
    # 节点里手填了代理就听用户的，别偷偷改
    if getattr(cfg, "proxy", ""):
        return False
    if getattr(session, "_draftbench_direct", False):
        return False
    return _env_proxy_on()


def _use_direct(session: requests.Session) -> None:
    """把这条会话切成直连：不再读 HTTP(S)_PROXY，也不再带 proxies。"""
    try:
        session.proxies.clear()
    except Exception:  # noqa: BLE001
        pass
    session.trust_env = False
    setattr(session, "_draftbench_direct", True)


def _short(exc: Exception, limit: int = 160) -> str:
    text = " ".join(str(exc).split())
    return text[:limit] + ("…" if len(text) > limit else "")


def _request(session: requests.Session, cfg: APIConfig, method: str, url: str, **kwargs) -> requests.Response:
    """发一次请求；环境变量里的代理连不上时，自动切直连再试一次。"""
    try:
        return session.request(method, url, timeout=cfg.timeout, **kwargs)
    except (requests.Timeout, requests.ConnectionError) as exc:
        if not (_can_fallback(session, cfg) and _looks_like_proxy_failure(exc)):
            raise
        _use_direct(session)
        log(f"环境变量里的代理连不上（{_short(exc)}），已改为直连重试")
        return session.request(method, url, timeout=cfg.timeout, **kwargs)


def _interrupted() -> None:
    """让长轮询在用户点「取消」时尽快退出。

    throw_exception_if_processing_interrupted 会抛出 ComfyUI 的中断异常，
    这里不捕获，交给框架处理。
    """
    try:
        import comfy.model_management as mm
    except ImportError:
        return
    mm.throw_exception_if_processing_interrupted()


def _body_text(resp: requests.Response, limit: int = 1200) -> str:
    try:
        text = resp.text or ""
    except Exception:
        return ""
    return text[:limit]


def _error_message(resp: requests.Response) -> str:
    """尽量从上游 JSON 里取出人类可读的错误描述。"""
    body = _body_text(resp, 2000)
    try:
        data = resp.json()
    except Exception:
        return body
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            for key in ("message", "msg", "detail"):
                if err.get(key):
                    return str(err[key])
        if isinstance(err, str) and err:
            return err
        for key in ("message", "msg", "detail", "error_msg"):
            if data.get(key):
                return str(data[key])
    return body


# 网关把「账户额度不够」也塞进 4xx（实测 403，原文 Access to model '…' is denied by
# policy 'Overdraft limit exceeded'）。这跟节点参数、模型选择毫无关系，翻成人话，
# 免得又去降分辨率、换模型白折腾一轮。
_QUOTA_CODES = {402, 403}
_QUOTA_WORDS = (
    "overdraft",
    "insufficient quota",
    "insufficient_quota",
    "quota exceeded",
    "exceeded your current quota",
    "credit balance",
    "balance is too low",
    "insufficient balance",
    "payment required",
    "in arrears",
    "billing",
    "欠费",
    "额度不足",
    "余额不足",
)


def _quota_message(resp: requests.Response, original: str) -> str:
    """额度 / 欠费类 4xx 返回中文说明，不是这类问题返回空串。"""
    if resp.status_code not in _QUOTA_CODES:
        return ""
    low = (original or "").lower()
    # 限流也带 limit，别把「跑太快」误认成「没钱」
    if "rate limit" in low or "too many requests" in low:
        return ""
    if not any(word in low for word in _QUOTA_WORDS):
        return ""
    return (
        f"网关拒绝：这个账户的可用额度不够（HTTP {resp.status_code}｜网关原文：{original}）。"
        "这是账户侧的余额 / 透支上限问题，不是节点参数或模型选错了——"
        "降分辨率、换模型、重试都不会通。请到网关控制台充值或提高透支上限，"
        "或换一条还有额度的密钥（节点「Key名称」可以切），然后重跑。"
    )


def _auth_message(status: int, url: str, original: str) -> str:
    """401 / 403 鉴权失败翻成人话；踩过两次同一个坑，这里直接点名。"""
    if status not in (401, 403):
        return ""
    low = (original or "").lower()
    # 额度不足也是 403，但那类在 _quota_message 里已经先处理过
    if "overdraft" in low or "额度" in low or "欠费" in low:
        return ""
    host = url.split("//", 1)[-1].split("/", 1)[0].lower()
    if host.startswith("llm.runninghub."):
        return (
            f"RunningHub 大模型接口拒绝了这次请求（HTTP {status}）。"
            "最常见是密钥站点不匹配：.ai 的密钥只能配 llm.runninghub.ai，.cn 的密钥只能配 llm.runninghub.cn，"
            "两边不通用；其次是模型名不在这站的清单里（.ai 90 个、.cn 31 个，可用 GET /v1/models 核对）。"
            "「RH 配置」节点默认会按密钥自动识别站点，识别错时可以手动指定。"
            f"网关原文：{original}"
        )
    if host.endswith("runninghub.ai") or host.endswith("runninghub.cn"):
        return (
            f"RunningHub 主站拒绝了这次请求（HTTP {status}）。主站只有 /openapi/v2 任务式接口，"
            "没有 /chat/completions —— 文本模型要走 llm.runninghub.ai/v1。"
            "图像 / 视频 / 音频请用「CaiZidong视觉工场 RH 配置」节点，地址它会自动配对；"
            f"另外 .ai 与 .cn 的密钥不通用。网关原文：{original}"
        )
    return ""


def _sleep_backoff(cfg: APIConfig, attempt: int) -> None:
    time.sleep(min(20.0, 1.5 ** attempt))


def _send(session: requests.Session, cfg: APIConfig, method: str, url: str, **kwargs) -> requests.Response:
    last_exc: Exception | None = None
    attempts = cfg.max_retries + 1
    for attempt in range(attempts):
        _interrupted()
        try:
            resp = _request(session, cfg, method, url, **kwargs)
        except requests.ReadTimeout as exc:
            # 读超时说明请求已经发出去、可能正在上游计费运行，重发就是重复扣费；
            # 这类情况只报错不重试，让用户自己决定调大超时还是降低分辨率。
            raise APIError(
                f"等待 {url} 响应超时（{cfg.timeout}s）。请求可能仍在网关侧执行，"
                "已停止重试以免重复计费。可调大「超时(秒)」或降低分辨率后重跑。"
            ) from exc
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_exc = exc
            if attempt < attempts - 1:
                log(f"网络异常，{method} {url} 第 {attempt + 1} 次失败：{exc}，准备重试")
                _sleep_backoff(cfg, attempt)
                continue
            raise APIError(f"请求 {url} 失败：{exc}") from exc

        if resp.status_code < 400:
            return resp

        # 4xx 里只有限流类值得重试，鉴权/参数错误直接报错
        if resp.status_code in _RETRY_STATUS and attempt < attempts - 1:
            log(f"HTTP {resp.status_code}，{method} {url} 重试中（{attempt + 1}/{attempts - 1}）")
            _sleep_backoff(cfg, attempt)
            continue

        detail = _error_message(resp)
        raise APIError(
            _quota_message(resp, detail)
            or _auth_message(resp.status_code, url, detail)
            or f"{method} {url} 返回 HTTP {resp.status_code}：{detail}",
            status=resp.status_code,
            body=_body_text(resp),
        )

    raise APIError(f"请求 {url} 未成功：{last_exc}")


def request_json(
    session: requests.Session,
    cfg: APIConfig,
    method: str,
    url: str,
    payload: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """发送 JSON 请求并返回解析后的 dict。"""
    body = json.dumps(payload, ensure_ascii=False) if payload is not None else None
    resp = _send(session, cfg, method, url, data=body, headers=cfg.headers(headers, json_body=True))
    if not resp.content:
        return {}
    try:
        return resp.json()
    except ValueError as exc:
        raise APIError(f"{url} 返回的不是 JSON：{_body_text(resp, 400)}") from exc


def request_multipart(
    session: requests.Session,
    cfg: APIConfig,
    method: str,
    url: str,
    data: Dict[str, Any],
    files: Iterable[tuple],
    headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """multipart/form-data 请求，用于 /images/edits 这类需要上传文件的接口。"""
    # Content-Type 交给 requests 自动生成，否则 boundary 会丢
    hdrs = cfg.headers(headers, json_body=False)
    hdrs.pop("Content-Type", None)
    clean = {k: ("" if v is None else (str(v).lower() if isinstance(v, bool) else str(v))) for k, v in data.items()}
    resp = _send(session, cfg, method, url, data=clean, files=list(files), headers=hdrs)
    if not resp.content:
        return {}
    try:
        return resp.json()
    except ValueError as exc:
        raise APIError(f"{url} 返回的不是 JSON：{_body_text(resp, 400)}") from exc


def download_bytes(session: requests.Session, cfg: APIConfig, url: str, max_mb: float = 512.0) -> bytes:
    """下载远端素材（图片 / 视频），带体积上限保护。"""
    hdrs = cfg.headers(json_body=False)
    hdrs.pop("Content-Type", None)
    # 走 CDN 的签名地址通常不需要鉴权头，但带上一般无害
    resp = _send(session, cfg, "GET", url, headers=hdrs, stream=True)
    limit = int(max_mb * 1024 * 1024)
    chunks: list[bytes] = []
    total = 0
    for chunk in resp.iter_content(chunk_size=1 << 16):
        if not chunk:
            continue
        total += len(chunk)
        if total > limit:
            raise APIError(f"下载 {url} 超过 {max_mb:.0f}MB 上限，已中止")
        chunks.append(chunk)
    return b"".join(chunks)

def request_bytes(
    session: requests.Session,
    cfg: APIConfig,
    method: str,
    url: str,
    payload: dict | None = None,
    max_mb: float = 128.0,
) -> bytes:
    """请求一个直接返回二进制体的接口（如 /audio/speech 直接回音频），返回原始字节。"""
    resp = _send(session, cfg, method, url, json=payload)
    data = resp.content or b""
    head = data[:300].lstrip()
    if head[:1] in (b"{", b"[") and b"error" in head.lower():
        raise APIError(f"{url} 返回了错误而不是音频：{_body_text(resp)}")
    if len(data) > max_mb * 1024 * 1024:
        raise APIError(f"{url} 返回体超过 {max_mb:.0f}MB 上限，已中止")
    if not data:
        raise APIError(f"{url} 返回了空内容")
    return data
