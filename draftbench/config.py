"""稿台 配置对象。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict


class ConfigError(Exception):
    """配置不合法（base_url 为空、extra_headers 不是合法 JSON 等）。"""


# 允许从环境变量读取 Key，避免把密钥明文写进工作流 JSON。
_ENV_KEYS = ("COMFY_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_KEY", "API_KEY")

# 常见中转站 / 官方地址，仅作为 README 里的提示，不参与逻辑
DEFAULT_BASE_URL = "https://api.openai.com/v1"


@dataclass
class APIConfig:
    """一次请求所需的全部连接参数。

    该对象只在运行时于节点之间传递，不会被序列化进工作流。
    """

    base_url: str
    api_key: str = ""
    timeout: float = 120.0
    max_retries: int = 2
    proxy: str = ""
    extra_headers: Dict[str, str] = field(default_factory=dict)

    def url(self, path: str) -> str:
        """拼接完整 URL；已带协议头的 path 原样返回。"""
        if path.startswith("http://") or path.startswith("https://"):
            return path
        return f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"

    def headers(self, extra: Dict[str, str] | None = None, json_body: bool = True) -> Dict[str, str]:
        h: Dict[str, str] = {}
        if json_body:
            h["Content-Type"] = "application/json"
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        h.update(self.extra_headers)
        if extra:
            h.update(extra)
        return h

    def proxies(self) -> Dict[str, str] | None:
        if not self.proxy:
            return None
        return {"http": self.proxy, "https": self.proxy}


def resolve_api_key(raw: str) -> str:
    """用户留空时回退到环境变量。"""
    key = (raw or "").strip()
    if key:
        return key
    for name in _ENV_KEYS:
        val = os.environ.get(name, "").strip()
        if val:
            return val
    return ""


def _parse_headers(raw: str) -> Dict[str, str]:
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"extra_headers 不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError("extra_headers 必须是 JSON 对象，例如 {\"X-Api-Version\": \"1\"}")
    return {str(k): str(v) for k, v in data.items()}


def build_config(
    base_url: str,
    api_key: str = "",
    timeout: float = 120.0,
    max_retries: int = 2,
    proxy: str = "",
    extra_headers: str = "{}",
) -> APIConfig:
    base = (base_url or "").strip()
    if not base:
        raise ConfigError("base_url 不能为空，例如 https://api.example.com/v1")
    if not base.startswith(("http://", "https://")):
        raise ConfigError(f"base_url 需要以 http:// 或 https:// 开头，当前为：{base}")
    return APIConfig(
        base_url=base,
        api_key=resolve_api_key(api_key),
        timeout=max(1.0, float(timeout)),
        max_retries=max(0, int(max_retries)),
        proxy=(proxy or "").strip(),
        extra_headers=_parse_headers(extra_headers),
    )


def merge_json_override(payload: Dict[str, Any], raw: str) -> Dict[str, Any]:
    """把用户填写的 extra_body(JSON) 合并进请求体；同名键覆盖默认值。"""
    text = (raw or "").strip()
    if not text:
        return payload
    try:
        extra = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"extra_body 不是合法 JSON：{exc}") from exc
    if not isinstance(extra, dict):
        raise ConfigError("extra_body 必须是 JSON 对象，例如 {\"watermark\": false}")
    payload.update(extra)
    return payload