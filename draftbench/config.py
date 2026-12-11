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

# 「Key名称」下拉里那个「不用名称」的选项值。工作流里存的就是这串字。
NO_KEY_NAME = "（不按名称）"

# 密钥条目里允许出现的字段写法（比较前会统一小写、去掉空格 / 下划线 / 连字符）。
_FIELD_BASE = {"baseurl", "url", "endpoint", "apiurl", "接口地址", "地址", "接口"}
_FIELD_KEY = {"apikey", "key", "token", "secret", "密钥", "key值"}
_FIELD_NAME = {"key名称", "名称", "name", "title"}


@dataclass
class KeyEntry:
    """密钥文件里的一条配置：名字 + 接口地址 + 密钥。"""

    name: str = ""
    base_url: str = ""
    api_key: str = ""
    source: str = ""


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


def _norm_field(text: str) -> str:
    """字段名归一：小写、去掉空格 / 下划线 / 连字符。"""
    return "".join(ch for ch in str(text or "").strip().lower() if ch not in " _-　")


def _clean_value(text: str) -> str:
    return str(text or "").strip().strip("\"'").strip()


def parse_key_entries(text: str, source: str = "") -> list:
    """解析密钥文件文本，返回 KeyEntry 列表。

    支持两种写法，可混用：

        [主网关]                      # 方括号里是 Key名称
        接口地址 = https://x.com/v1
        密钥 = crr_xxx

        sk-xxx                        # 老写法：裸密钥，没有名字

    也接受 `base_url` / `api_key` / `name` 等英文字段名，空行与 # 注释会被跳过。
    """
    entries: list = []
    current = None

    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue

        if line.startswith("[") and line.endswith("]"):
            current = KeyEntry(name=_clean_value(line[1:-1]), source=source)
            entries.append(current)
            continue

        if "=" in line:
            head, _, tail = line.partition("=")
            field = _norm_field(head)
            value = _clean_value(tail)
            if current is None:
                if field in _FIELD_NAME:
                    current = KeyEntry(name=value, source=source)
                    entries.append(current)
                    continue
                current = KeyEntry(source=source)
                entries.append(current)
            if field in _FIELD_BASE:
                current.base_url = value
            elif field in _FIELD_KEY:
                current.api_key = value
            elif field in _FIELD_NAME:
                current.name = value
            else:
                # 老写法 `KEY=xxx` / `OPENAI_API_KEY=xxx`：认不出字段名就把值当密钥
                current.api_key = current.api_key or value
            continue

        # 没有等号的裸行
        if current is None:
            current = KeyEntry(source=source)
            entries.append(current)
        if line.startswith(("http://", "https://")) and not current.base_url:
            current.base_url = _clean_value(line)
        elif not current.api_key:
            current.api_key = _clean_value(line)
        else:
            # 当前条目已经填过密钥，这一行就当成一条新的无名密钥
            current = KeyEntry(api_key=_clean_value(line), source=source)
            entries.append(current)

    return [e for e in entries if e.name or e.api_key or e.base_url]


def parse_key_entries_file(path: str) -> list:
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            return parse_key_entries(handle.read(), source=path)
    except (OSError, UnicodeDecodeError):
        return []


def load_key_entries(explicit: str = "") -> list:
    """读密钥文件里的条目。

    指定了路径就只读那一个文件；没指定则按候选顺序读全部，同名条目以先出现的为准。
    """
    if (explicit or "").strip():
        paths = [os.path.expanduser(explicit.strip())]
    else:
        paths = key_file_candidates()

    out: list = []
    seen = set()
    for path in paths:
        if not os.path.isfile(path):
            continue
        for entry in parse_key_entries_file(path):
            key = entry.name or f"__unnamed__{len(out)}"
            if key in seen:
                continue
            seen.add(key)
            out.append(entry)
    return out


def normalize_key_name(value) -> str:
    text = str(value or "").strip()
    return "" if text == NO_KEY_NAME else text


def key_name_options(explicit: str = "") -> list:
    """「Key名称」下拉的候选值。第一个永远是「不按名称」。"""
    names = [e.name for e in load_key_entries(explicit) if e.name]
    return [NO_KEY_NAME] + names


def find_key_entry(name, explicit: str = "") -> "KeyEntry | None":
    want = normalize_key_name(name)
    if not want:
        return None
    for entry in load_key_entries(explicit):
        if entry.name == want:
            return entry
    return None


def read_key_file(path: str) -> str:
    """读一个密钥文件，返回第一条可用密钥（老接口保持兼容）。"""
    for entry in parse_key_entries_file(path):
        if entry.api_key:
            return entry.api_key
    return ""


def resolve_api_key_with_source(raw: str, key_file: str = "", key_name: str = "") -> tuple[str, str]:
    """按「节点输入 > 指定的 Key名称 > 文件里的条目 > 环境变量」取密钥，并说明来源。"""
    key = (raw or "").strip()
    if key:
        return key, "节点输入"

    entry = find_key_entry(key_name, key_file)
    if entry and entry.api_key:
        return entry.api_key, f"文件 {entry.source} · Key名称「{entry.name}」"

    for path in key_file_candidates(key_file):
        if not os.path.isfile(path):
            continue
        for item in parse_key_entries_file(path):
            if item.api_key:
                tag = f" · Key名称「{item.name}」" if item.name else ""
                return item.api_key, f"文件 {path}{tag}"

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
    key_name: str = "",
) -> APIConfig:
    # 选了 Key名称 且条目里写了接口地址，就以条目为准（前端也会同步把地址填进控件）
    entry = find_key_entry(key_name, key_file)
    base = (entry.base_url if entry and entry.base_url else (base_url or "")).strip()
    if not base:
        raise ConfigError(
            "接口地址不能为空：在「接口地址」里填，或在密钥文件里给该 Key名称 配一行 base_url"
        )
    if not base.startswith(("http://", "https://")):
        raise ConfigError(f"接口地址需要以 http:// 或 https:// 开头，当前为：{base}")
    key, source = resolve_api_key_with_source(api_key, key_file, key_name)
    if entry and entry.name and key and key == (api_key or "").strip():
        source = f"节点输入（接口地址取自 Key名称「{entry.name}」）"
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