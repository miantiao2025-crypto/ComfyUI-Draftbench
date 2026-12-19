"""CaiZidong视觉工场 配置对象。"""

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
    # v2.16.0：配置节点上选的文本 / 图像 / 视频模型（键：text / image / video），
    # 生成节点自己填了模型就以生成节点为准
    models: Dict[str, str] = field(default_factory=dict)
    # v2.21.0：来自「RH 配置」节点时，protocol 是 runninghub，另外带上这个模型的
    # 接口路径 / 类型 / 名字，好让图像、视频节点改走任务式接口
    protocol: str = "openai"
    rh_path: str = ""
    rh_kind: str = ""
    rh_model: str = ""
    # v2.26.0：RH 配置节点一次可以指定四类模型，这里按类型存各家的
    # 路径 / 模型 / 站点地址；生成节点用 rh_client.resolve_for() 取自己那一类
    rh_site: str = "ai"
    rh_targets: Dict[str, Dict[str, str]] = field(default_factory=dict)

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


# ------------------------------------------------------------------ 模型选择（v2.16.0）
# 配置节点上的三个下拉：文本 / 图像 / 视频。生成节点自己填了模型就以生成节点为准。
# 网关的 /models 只返回它自己的两个代理模型名，拿不到真实清单，所以这里给一份常用清单，
# 认不出名单里的模型就选「自定义…」手填。
NO_MODEL = "（不指定）"
CUSTOM_MODEL = "自定义…"

TEXT_MODELS = [
    "gpt-6-sol",
    "gpt-5",
    "gpt-5-mini",
    "gpt-4o",
    "gpt-4o-mini",
    "claude-sonnet-4-5",
    "gemini-2-5-pro",
    "deepseek-v3-2",
]
IMAGE_MODELS = [
    "gpt-image-2.6-flare",
    "gpt-image-1",
    "gpt-image-1-mini",
    "doubao-seedream-4-0",
    "seedream-3.0",
    "qwen-image",
    "dall-e-3",
]
VIDEO_MODELS = [
    "doubao-seedance-2-5-flash-261115-r2v",
    "doubao-seedance-2-0",
    "sora-2",
    "veo-3",
    "kling-2-5",
    "hailuo-02",
]
# v2.25.0：音频这一类补上（语音 / 歌曲节点用）。RunningHub 的两个放前面，
# 后面几个是常见 OpenAI 兼容 TTS 名，方便别的网关也能直接用。
AUDIO_MODELS = [
    "rh-doubao-tts-2.0",
    "rh-suno-custom-v5",
    "gpt-4o-mini-tts",
    "tts-1",
]

MODEL_KINDS = {"text": TEXT_MODELS, "image": IMAGE_MODELS, "video": VIDEO_MODELS, "audio": AUDIO_MODELS}
# 四个下拉的显示名：文案 / 图像 / 音频 / 视频
MODEL_KIND_LABELS = {"text": "文案模型", "image": "图像模型", "video": "视频模型", "audio": "音频模型"}

# 两边都没指定时用的内置默认（与各节点原来的默认值保持一致，行为不变）
DEFAULT_TEXT_MODEL = "gpt-4o-mini"
DEFAULT_IMAGE_MODEL = "gpt-image-1"
DEFAULT_VIDEO_MODEL = "sora-2"

# 模型清单可以放在自己的 json 里改（v2.17.0）。测试 / 多实例可以用环境变量指到别处。
ENV_MODELS_FILE = "DRAFTBENCH_MODELS_FILE"
_MODELS_TEMPLATE = {
    "_说明": "CaiZidong视觉工场的模型候选清单：改这里不用动代码，改完重启 ComfyUI 生效。text / image / video / audio 对应文案 / 图像 / 视频 / 音频四类，删成空数组就只用内置默认。清单里没有的模型，在下拉里选「自定义…」手填即可。",
    "text": TEXT_MODELS,
    "image": IMAGE_MODELS,
    "video": VIDEO_MODELS,
    "audio": AUDIO_MODELS,
}
# 用过的模型会自动记在这里，下次直接在候选里出现
_USED_CACHE: Dict[str, Any] = {"path": "", "mtime": None, "data": {}}
_MODELS_CACHE: Dict[str, Any] = {"path": "", "mtime": None, "data": {}}


def models_file() -> str:
    """模型清单文件路径（可在环境变量里改）。"""
    explicit = os.environ.get(ENV_MODELS_FILE, "").strip()
    if explicit:
        return os.path.expanduser(explicit)
    return os.path.join(os.path.expanduser("~"), ".draftbench", "models.json")


def _used_file() -> str:
    return os.path.join(os.path.dirname(models_file()), "models_used.json")


def _read_json(path: str, cache: Dict[str, Any]) -> Dict[str, Any]:
    """读 json，按 mtime 做缓存（节点每次创建都会问候选清单，别每次真读盘）。"""
    try:
        stat = os.stat(path)
    except OSError:
        cache.update({"path": path, "mtime": None, "data": {}})
        return {}
    if cache.get("path") == path and cache.get("mtime") == stat.st_mtime:
        return cache.get("data") or {}
    data: Dict[str, Any] = {}
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            loaded = json.load(handle)
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, ValueError):
        data = {}
    cache.update({"path": path, "mtime": stat.st_mtime, "data": data})
    return data


def _write_json(path: str, data: Dict[str, Any]) -> bool:
    """原子写：先写临时文件再换名，写盘失败不抛（不能因为记个模型名把出图搞挂）。"""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def _kind_values(raw) -> list:
    """从清单里取某一类的名字列表，过滤空值与非字符串。"""
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def _catalog_kind(kind: str) -> list:
    """用户清单里这一类的名字；文件不存在这项就用内置默认。"""
    data = _read_json(models_file(), _MODELS_CACHE)
    values = _kind_values(data.get(kind))
    if kind == "text" and not values:
        values = _kind_values(data.get("文本"))
    elif kind == "image" and not values:
        values = _kind_values(data.get("图像"))
    elif kind == "video" and not values:
        values = _kind_values(data.get("视频"))
    elif kind == "audio" and not values:
        values = _kind_values(data.get("音频"))
    return values or list(MODEL_KINDS.get(kind, []))


def ensure_models_file() -> str:
    """第一次用到时把默认清单落盘，方便直接打开改。"""
    path = models_file()
    if os.path.isfile(path):
        return path
    _write_json(path, _MODELS_TEMPLATE)
    return path


def used_models(kind: str) -> list:
    """跑成功过的模型名（最近的在前）。"""
    data = _read_json(_used_file(), _USED_CACHE)
    return list(reversed(_kind_values(data.get(kind))))


def remember_model(kind: str, name) -> bool:
    """把跑成功的模型名记下来，下次直接出现在下拉里。同类超过 12 个就丢最老的。"""
    text = str(name or "").strip()
    if not text:
        return False
    path = _used_file()
    data = _read_json(path, _USED_CACHE)
    current = _kind_values(data.get(kind))
    if text in current:
        return False
    current.append(text)
    data[kind] = current[-12:]
    if not _write_json(path, data):
        return False
    _USED_CACHE.update({"path": path, "mtime": None, "data": {}})
    return True


def model_options(kind: str) -> list:
    """某个类别下拉的候选值：不指定 + 用过的 + 自己的清单 + 自定义。"""
    ensure_models_file()
    out = [NO_MODEL]
    for name in used_models(kind) + _catalog_kind(kind):
        if name not in out:
            out.append(name)
    out.append(CUSTOM_MODEL)
    return out


def resolve_model_choice(choice, custom: str = "") -> str:
    """把下拉选中的项翻成真实模型名；「不指定」返回空串。"""
    text = str(choice or "").strip()
    if not text or text == NO_MODEL:
        return ""
    if text == CUSTOM_MODEL:
        return str(custom or "").strip()
    return text


def pick_model(api_config, kind: str, own, fallback: str = "", log=None) -> str:
    """决定这次请求用哪个模型。

    顺序：生成节点自己填的 > 配置节点上选的 > 内置默认。
    生成节点填了就一直用它，配置节点同类的选择不参与（只打一行日志说明被忽略）。
    """
    chosen = ""
    models = getattr(api_config, "models", None) or {}
    if isinstance(models, dict):
        chosen = str(models.get(kind, "") or "").strip()

    label = MODEL_KIND_LABELS.get(kind, kind)
    own_text = str(own or "").strip()
    if own_text:
        if chosen and chosen != own_text and log:
            log(f"模型取生成节点：{own_text}（配置节点的「{label}」{chosen} 已忽略）")
        return own_text
    if chosen:
        if log:
            log(f"模型取自配置节点「{label}」：{chosen}")
        return chosen
    if fallback and log:
        log(f"没指定模型，按内置默认 {fallback}（配置节点上可一次性设好）")
    return fallback