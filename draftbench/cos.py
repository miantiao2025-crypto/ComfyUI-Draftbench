"""腾讯云 COS 直传：只用标准库做 v5 签名，不引入 SDK 依赖。

密钥三档来源（与网关密钥的规矩一致，节点里填的最高优先）：
1. 节点上的控件
2. 本地配置文件 ~/.draftbench/cos.json
3. 环境变量 COS_SECRET_ID / COS_SECRET_KEY / COS_BUCKET / COS_REGION
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Optional
from urllib.parse import quote

CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".draftbench", "cos.json")
FIELDS = ("secret_id", "secret_key", "bucket", "region")
ENV_NAMES = {
    "secret_id": "COS_SECRET_ID",
    "secret_key": "COS_SECRET_KEY",
    "bucket": "COS_BUCKET",
    "region": "COS_REGION",
}
CONTENT_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
}


class CosError(RuntimeError):
    """上传失败，带上 COS 返回的 Code / Message，方便直接看懂。"""


def load_config() -> dict[str, str]:
    """读本地配置文件；坏文件当成没有，不让节点因为配置挂了。"""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: str(data.get(key) or "").strip() for key in FIELDS}


def resolve_config(
    secret_id: str = "",
    secret_key: str = "",
    bucket: str = "",
    region: str = "",
) -> dict[str, str]:
    """节点控件 > 配置文件 > 环境变量。"""
    stored = load_config()
    given = {"secret_id": secret_id, "secret_key": secret_key, "bucket": bucket, "region": region}
    out: dict[str, str] = {}
    for key in FIELDS:
        value = (given.get(key) or "").strip() or stored.get(key, "") or os.environ.get(ENV_NAMES[key], "")
        out[key] = value.strip()
    missing = [key for key in FIELDS if not out[key]]
    if missing:
        names = "、".join({"secret_id": "SecretId", "secret_key": "SecretKey", "bucket": "桶名", "region": "地域"}[key] for key in missing)
        raise CosError(
            f"COS 配置不全，缺 {names}。"
            f"填到节点上，或写进 {CONFIG_PATH}（secret_id / secret_key / bucket / region 四个字段）"
        )
    return out


def _hmac_sha1(key: bytes, message: str) -> str:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha1).hexdigest()


def _uri_path(object_key: str) -> str:
    return "/" + "/".join(quote(part, safe="") for part in object_key.lstrip("/").split("/"))


def authorization(secret_id: str, secret_key: str, host: str, object_key: str, method: str = "put") -> str:
    """COS v5 签名（q-header-list 只签 host，够用且最不容易出错）。"""
    start = int(time.time()) - 60
    end = start + 3600
    key_time = f"{start};{end}"
    sign_key = _hmac_sha1(secret_key.encode("utf-8"), key_time)
    http_string = f"{method.lower()}\n{_uri_path(object_key)}\n\nhost={host}\n"
    string_to_sign = f"sha1\n{key_time}\n{hashlib.sha1(http_string.encode('utf-8')).hexdigest()}\n"
    signature = _hmac_sha1(sign_key.encode("utf-8"), string_to_sign)
    return (
        "q-sign-algorithm=sha1"
        f"&q-ak={secret_id}"
        f"&q-sign-time={key_time}"
        f"&q-key-time={key_time}"
        "&q-header-list=host"
        "&q-url-param-list="
        f"&q-signature={signature}"
    )


def object_url(bucket: str, region: str, object_key: str) -> str:
    return f"https://{bucket}.cos.{region}.myqcloud.com{_uri_path(object_key)}"


def content_type_for(name: str, fallback: str = "application/octet-stream") -> str:
    _, ext = os.path.splitext(name.lower())
    return CONTENT_TYPES.get(ext, fallback)


def _proxy_failure(exc: "urllib.error.URLError") -> bool:
    """判断这次失败是不是「环境变量里的代理没开」。"""
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, ConnectionRefusedError):
        return True
    text = str(reason).lower()
    return "10061" in text or "refused" in text or "proxy" in text


def _urlopen(request: "urllib.request.Request", timeout: int):
    """发请求；环境变量带来的代理连不上时，自动直连再试一次。

    ComfyUI 的启动脚本可能为了 ComfyUI-Manager 设了 HTTP(S)_PROXY，代理客户端一关，
    urllib 也会跟着报 10061。COS 是国内直连最快的，退回直连不影响结果。
    """
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.URLError as exc:
        if not _proxy_failure(exc):
            raise
        print(f"[CaiZidong视觉工场] COS 环境代理连不上（{exc.reason}），已改为直连重试", flush=True)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(request, timeout=timeout)


def put_object(
    data: bytes,
    object_key: str,
    bucket: str,
    region: str,
    secret_id: str,
    secret_key: str,
    content_type: Optional[str] = None,
    timeout: int = 300,
) -> str:
    """PUT 一个对象，返回公网 URL。"""
    host = f"{bucket}.cos.{region}.myqcloud.com"
    url = object_url(bucket, region, object_key)
    request = urllib.request.Request(url, data=data, method="PUT")
    request.add_header("Authorization", authorization(secret_id, secret_key, host, object_key, "put"))
    request.add_header("Content-Type", content_type or content_type_for(object_key))
    request.add_header("Content-Length", str(len(data)))
    try:
        with _urlopen(request, timeout=timeout) as response:
            if response.status not in (200, 201, 204):
                raise CosError(f"上传失败：HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        raise CosError(_describe(exc, object_key)) from exc
    except urllib.error.URLError as exc:
        raise CosError(f"连不上 COS（{exc.reason}）。检查网络或代理设置") from exc
    return url


def _describe(exc: "urllib.error.HTTPError", object_key: str) -> str:
    body = b""
    try:
        body = exc.read()
    except Exception:  # noqa: BLE001
        pass
    text = body.decode("utf-8", "replace")
    code = message = ""
    for tag, target in (("Code", "code"), ("Message", "message")):
        start = text.find(f"<{tag}>")
        end = text.find(f"</{tag}>")
        if start >= 0 and end > start:
            value = text[start + len(tag) + 2 : end]
            if target == "code":
                code = value
            else:
                message = value
    detail = f"{code} {message}".strip() or text[:160].strip()
    hints = {
        "SignatureDoesNotMatch": "SecretKey 不对（注意别把界面上的分隔斜杠带进来）",
        "AccessDenied": "密钥没有这个桶的写权限，或桶被设成了禁止写入",
        "NoSuchBucket": "桶名或地域填错了",
        "InvalidAccessKeyId": "SecretId 不对",
    }
    hint = hints.get(code, "")
    return f"上传 {object_key} 失败：HTTP {exc.code} {detail}" + (f"（{hint}）" if hint else "")


def probe(secret_id: str = "", secret_key: str = "", bucket: str = "", region: str = "") -> str:
    """发一个极小对象验证配置能不能用，返回可读结论。"""
    config = resolve_config(secret_id, secret_key, bucket, region)
    key = f"draftbench/_probe/{int(time.time())}.txt"
    url = put_object(
        b"draftbench probe",
        key,
        config["bucket"],
        config["region"],
        config["secret_id"],
        config["secret_key"],
        "text/plain; charset=utf-8",
    )
    return f"上传成功，公网地址可用：{url}"


def describe_config(config: dict[str, Any]) -> str:
    return f"{config.get('bucket')} @ {config.get('region')}"


def object_exists(object_key: str, bucket: str, region: str, secret_id: str, secret_key: str, timeout: int = 30) -> bool:
    """HEAD 一下对象在不在。不为「是否上传」做判断之外的用途。"""
    host = f"{bucket}.cos.{region}.myqcloud.com"
    url = object_url(bucket, region, object_key)
    request = urllib.request.Request(url, method="HEAD")
    request.add_header("Authorization", authorization(secret_id, secret_key, host, object_key, "head"))
    try:
        with _urlopen(request, timeout=timeout) as response:
            return response.status == 200
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        raise CosError(_describe(exc, object_key)) from exc
    except urllib.error.URLError as exc:
        raise CosError(f"连不上 COS（{exc.reason}）") from exc


def content_key(data: bytes, ext: str, folder: str = "draftbench/ref") -> str:
    """内容哈希当对象名：同一份字节永远同一个 key，复跑不会堆副本。"""
    stem = hashlib.sha1(data).hexdigest()[:20]
    folder = (folder or "").strip().strip("/")
    name = f"{stem}{ext if ext.startswith('.') else '.' + ext}"
    return f"{folder}/{name}" if folder else name


def ensure_object(
    data: bytes,
    ext: str,
    folder: str = "draftbench/ref",
    secret_id: str = "",
    secret_key: str = "",
    bucket: str = "",
    region: str = "",
    content_type: Optional[str] = None,
    timeout: int = 300,
) -> str:
    """有就复用、没有才传，返回公网 URL。

    键名由内容哈希决定，所以同一段视频跑十次只有一次真上传。
    """
    config = resolve_config(secret_id, secret_key, bucket, region)
    key = content_key(data, ext, folder)
    url = object_url(config["bucket"], config["region"], key)
    if object_exists(key, config["bucket"], config["region"], config["secret_id"], config["secret_key"]):
        return url
    return put_object(
        data,
        key,
        config["bucket"],
        config["region"],
        config["secret_id"],
        config["secret_key"],
        content_type or content_type_for(key),
        timeout=timeout,
    )