"""跨运行记忆：哪些模型不收采样参数、哪些网关不收 multipart。

目的很朴素——同一个坑只踩一次。首次撞到 400 后把结论落盘，之后的请求直接走
能成功的形态，不再「先失败再重试」，省掉一次白跑的往返。
记录文件：<包目录>/.state/compat.json，删掉即可重新探测。
"""

from __future__ import annotations

import json
import os
import threading
import urllib.parse

_PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 测试可以把记录目录指到临时位置，避免污染真实安装里的学习结果
_STATE_DIR = os.environ.get("DRAFTBENCH_STATE_DIR") or os.path.join(_PKG_DIR, ".state")
_STATE_PATH = os.path.join(_STATE_DIR, "compat.json")

_lock = threading.Lock()
_cache: dict[str, list[str]] | None = None


def state_dir() -> str:
    """本包的私有状态目录（缓存、学习结果都放这里）。"""
    return _STATE_DIR

_DEFAULTS: dict[str, list[str]] = {
    "slim_models": [],  # 只接受 model / messages / stream 的模型
    "json_upload_hosts": [],  # 不接受 multipart 上传的网关主机
}


def _load() -> dict[str, list[str]]:
    global _cache
    if _cache is not None:
        return _cache
    data = {key: list(value) for key, value in _DEFAULTS.items()}
    try:
        with open(_STATE_PATH, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            for key in data:
                value = raw.get(key)
                if isinstance(value, list):
                    data[key] = [str(item) for item in value if str(item).strip()]
    except (OSError, ValueError):
        pass
    _cache = data
    return data


def _persist(data: dict[str, list[str]]) -> None:
    try:
        os.makedirs(_STATE_DIR, exist_ok=True)
        with open(_STATE_PATH, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        print(f"[CaiZidong视觉工场] 兼容性记录写入失败（不影响本次执行）：{exc}", flush=True)


def _remember(bucket: str, value: str) -> bool:
    """返回 True 表示是新记录，False 表示早就记过了。"""
    value = (value or "").strip()
    if not value:
        return False
    with _lock:
        data = _load()
        items = data[bucket]
        if value in items:
            return False
        items.append(value)
        _persist(data)
        return True


def host_key(base_url: str) -> str:
    """把 base_url 收敛成 host，换路径也不丢记录。"""
    try:
        parsed = urllib.parse.urlparse((base_url or "").strip())
        return (parsed.netloc or (base_url or "").strip()).lower()
    except ValueError:
        return (base_url or "").strip().lower()


# ---------------------------------------------------------------- 文本：采样参数
def is_slim_model(model: str) -> bool:
    return (model or "").strip() in _load()["slim_models"]


def remember_slim_model(model: str) -> bool:
    return _remember("slim_models", model)


# ---------------------------------------------------------------- 图像：上传格式
def prefers_json_upload(base_url: str) -> bool:
    return host_key(base_url) in _load()["json_upload_hosts"]


def remember_json_upload(base_url: str) -> bool:
    return _remember("json_upload_hosts", host_key(base_url))