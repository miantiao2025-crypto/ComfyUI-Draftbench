"""稿台 配置对象。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict


class ConfigError(Exception):
    """配置不合法（base_url 为空、extra_headers 不是合法 JSON 等）。"""


# 密钥来源：节点输入 > 本地文件 > 环境变量（ComfyUI 启动脚本里 set 的那种）。
_ENV_KEYS = ("DRAFTBENCH_API_KEY", "COMFY_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_KEY", "API_KEY")

# 指向密钥文件的环境变量：填了就读这个文件，省得每台机器改节点。
ENV_KEY_FILE = "DRAFTBENCH_KEY_FILE"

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
    api_key_source: str = ""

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


def _pkg_dir() -> str:
    """本包目录（custom_nodes/ComfyUI-Draftbench）。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _comfy_root() -> str:
    """ComfyUI 根目录，按 custom_nodes/<包名> 的层级反推。"""
    return os.path.dirname(os.path.dirname(_pkg_dir()))


def key_file_candidates(explicit: str = "") -> list[str]:
    """密钥文件的候选路径，按优先级排列（先填的先读）。"""
    out: list[str] = []
    if (explicit or "").strip():
        out.append(os.path.expanduser(explicit.strip()))
    env_file = os.environ.get(ENV_KEY_FILE, "").strip()
    if env_file:
        out.append(os.path.expanduser(env_file))
    out.append(os.path.join(_pkg_dir(), "api_key.txt"))
    out.append(os.path.join(_comfy_root(), ".draftbench_key"))
    out.append(os.path.join(os.path.expanduser("~"), ".draftbench", "api_key"))
    return out


def read_key_file(path: str) -> str:
    """读一个密钥文件：跳过空行与 # 注释，容忍 `KEY=xxx`、引号、BOM。"""
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            for line in handle:
                text = line.strip()
                if not text or text.startswith("#"):
                    continue
                if "=" in text:
                    head, _, tail = text.partition("=")
                    if head.strip().replace("_", "").isalnum():
                        text = tail.strip()
                return text.strip().strip("\"'").strip()
    except (OSError, UnicodeDecodeError):
        return ""
    return ""


def resolve_api_key_with_source(raw: str, key_file: str = "") -> tuple[str, str]:
    """按「节点输入 > 本地文件 > 环境变量」取密钥，同时返回来源说明，便于日志排查。"""
    key = (raw or "").strip()
    if key:
        return key, "节点输入"

    for path in key_file_candidates(key_file):
        if not os.path.isfile(path):
            continue
        found = read_key_file(path)
        if found:
            return found, f"文件 {path}"

    for name in _ENV_KEYS:
        val = os.environ.get(name, "").strip()
        if val:
            return val, f"环境变量 {name}"
    return "", ""


def resolve_api_key(raw: str, key_file: str = "") -> str:
    """只要密钥本体（老接口保持兼容）。"""
    return resolve_api_key_with_source(raw, key_file)[0]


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
    key_file: str = "",
) -> APIConfig:
    base = (base_url or "").strip()
    if not base:
        raise ConfigError("base_url 不能为空，例如 https://api.example.com/v1")
    if not base.startswith(("http://", "https://")):
        raise ConfigError(f"base_url 需要以 http:// 或 https:// 开头，当前为：{base}")
    key, source = resolve_api_key_with_source(api_key, key_file)
    return APIConfig(
        base_url=base,
        api_key=key,
        timeout=max(1.0, float(timeout)),
        max_retries=max(0, int(max_retries)),
        proxy=(proxy or "").strip(),
        extra_headers=_parse_headers(extra_headers),
        api_key_source=source,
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