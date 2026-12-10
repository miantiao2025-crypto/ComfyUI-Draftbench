"""预览节点的内容缓存。

用途：把「上一次真正收到的文本 / 图像」存下来。上游被 bypass、被删掉连线、或者干脆
没跑，预览节点照样能把上次的内容再吐一遍，下游不用跟着断。

存储位置：<state>/preview/<节点 id>/，文本在 meta.json，图像是一帧一个 PNG。
进程内另有一层内存缓存，避免每次执行都读盘。
"""

from __future__ import annotations

import json
import os
import shutil
import time

import torch
from PIL import Image

from .compat import state_dir
from .media import pil_to_tensor, tensor_to_pil

_MEM: dict[str, dict] = {}
# 最近一次发给前端的 ui 面板数据（文本 / 状态 / 缩略图条目），用于刷新页面后恢复显示
_UI_MEM: dict[str, dict] = {}

# 一帧一张 PNG，超过这个数量只留前面几帧（缓存是给人看和临时复用的，不做长期存档）
MAX_CACHED_FRAMES = 8


def empty_image() -> torch.Tensor:
    """0 张的 batch：下游按「没有素材」处理。"""
    return torch.zeros((0, 8, 8, 3), dtype=torch.float32)


def _node_dir(key: str) -> str:
    safe = "".join(ch for ch in str(key) if ch.isalnum() or ch in "_-") or "shared"
    path = os.path.join(state_dir(), "preview", safe)
    os.makedirs(path, exist_ok=True)
    return path


def _meta_path(key: str) -> str:
    return os.path.join(_node_dir(key), "meta.json")


def load(key: str) -> dict:
    """读缓存：{'text', 'images', 'updated'}；没有缓存时 text 为空、images 为 None。"""
    key = str(key)
    if key in _MEM:
        return _MEM[key]

    entry = {"text": "", "images": None, "updated": 0.0}
    path = _meta_path(key)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            meta = json.load(fh)
        entry["text"] = str(meta.get("text") or "")
        entry["updated"] = float(meta.get("updated") or 0.0)
        frames = []
        for name in sorted(n for n in os.listdir(_node_dir(key)) if n.startswith("frame_") and n.endswith(".png")):
            with Image.open(os.path.join(_node_dir(key), name)) as img:
                frames.append(pil_to_tensor(img.convert("RGB")))
        if frames:
            entry["images"] = torch.cat(frames, dim=0)
    except FileNotFoundError:
        pass
    except Exception:
        # 缓存坏了就当没有，不影响正常执行
        entry = {"text": "", "images": None, "updated": 0.0}

    _MEM[key] = entry
    return entry


def store(key: str, text: str | None = None, images: torch.Tensor | None = None) -> dict:
    """写入缓存。text / images 为 None 表示「这一路本次没有新内容」，保留旧值。"""
    key = str(key)
    entry = dict(load(key))
    folder = _node_dir(key)

    if text is not None:
        entry["text"] = str(text)
    if images is not None and torch.is_tensor(images) and images.shape[0] > 0:
        batch = images if images.ndim == 4 else images.unsqueeze(0)
        batch = batch[:MAX_CACHED_FRAMES]
        for name in os.listdir(folder):
            if name.startswith("frame_") and name.endswith(".png"):
                try:
                    os.remove(os.path.join(folder, name))
                except OSError:
                    pass
        for i in range(batch.shape[0]):
            tensor_to_pil(batch[i]).save(os.path.join(folder, f"frame_{i:03d}.png"))
        entry["images"] = batch

    entry["updated"] = time.time()
    try:
        with open(_meta_path(key), "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "text": entry["text"],
                    "updated": entry["updated"],
                    "frames": int(entry["images"].shape[0]) if torch.is_tensor(entry["images"]) else 0,
                },
                fh,
                ensure_ascii=False,
            )
    except OSError:
        pass

    _MEM[key] = entry
    return entry


def clear(key: str) -> None:
    """清空某个节点的缓存（内存 + 磁盘）。"""
    key = str(key)
    _MEM.pop(key, None)
    _UI_MEM.pop(key, None)
    folder = _node_dir(key)
    if os.path.isdir(folder):
        shutil.rmtree(folder, ignore_errors=True)


def _ui_path(key: str) -> str:
    return os.path.join(_node_dir(key), "ui.json")


def save_ui(key: str, ui: dict) -> dict:
    """把这次发给前端的面板数据落盘，刷新页面后前端能取回来重新显示。"""
    key = str(key)
    try:
        payload = json.loads(json.dumps(ui or {}, ensure_ascii=False))
    except Exception:
        payload = {}
    _UI_MEM[key] = payload
    try:
        with open(_ui_path(key), "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
    except OSError:
        pass
    return payload


def load_ui(key: str) -> dict | None:
    """读回面板数据；没有就返回 None。"""
    key = str(key)
    if key in _UI_MEM:
        return _UI_MEM[key]
    try:
        with open(_ui_path(key), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    _UI_MEM[key] = data
    return data


def stamp(value: float) -> str:
    """时间戳转成本地可读字符串。"""
    if not value:
        return ""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(value))