"""节点 5：提示词输入，支持用 @ 引用节点上接入的素材。

解决的问题：多图 / 多视频 / 多音频接进来之后，提示词里要写「第一张图的衣服、第二段视频的
运镜」，靠肉眼数接点很容易数错。这里把接入的素材自动编号，写 @ 就能指代，并且在下发前
校验编号是否真实存在，避免把 @图5 发给只有 3 张图的模型。

素材编号规则（与下游视频节点提交的顺序一致）：
- 图像：按接点顺序展开，一路 batch 有多张就继续往下编号
- 视频 / 音频：按接点顺序编号
- 文本：按接点顺序编号，@文本N 会被直接内联成那段文本
- 首帧 / 尾帧：各只有一个，写成 @首帧 / @尾帧

本节点只负责「编号 + 校验 + 内联文本」，素材本身仍要接到下游节点；
首帧 / 尾帧额外从对应输出口透传，可以直接接到视频节点的同名接点。
"""

from __future__ import annotations

import json
import re

import torch

from ..draftbench.http_api import log
from .video_node import _collect

_KIND_BY_ALIAS = {
    "图": "image",
    "图片": "image",
    "图像": "image",
    "image": "image",
    "视频": "video",
    "video": "video",
    "音频": "audio",
    "audio": "audio",
    "文本": "text",
    "text": "text",
    "首帧": "first_frame",
    "first_frame": "first_frame",
    "尾帧": "last_frame",
    "last_frame": "last_frame",
}

_LABEL = {
    "image": "图",
    "video": "视频",
    "audio": "音频",
    "text": "文本",
    "first_frame": "首帧",
    "last_frame": "尾帧",
}

# 首帧 / 尾帧没有序号，其余必须带序号
_REF_RE = re.compile(
    r"@\s*(首帧|尾帧|first_frame|last_frame|图片|图像|视频|音频|文本|图|image|video|audio|text)"
    r"(?:[\s_]*(\d+))?",
    re.IGNORECASE,
)

_EMPTY_IMAGE = None

# 图1–图4 单独透传的输出口数量（与 @图N 编号一一对应）
MAX_IMAGE_OUTPUTS = 4


def _empty_image():
    """没有接首帧 / 尾帧时给一个 0 张的 batch，下游按「没有素材」处理。"""
    global _EMPTY_IMAGE
    if _EMPTY_IMAGE is None:
        _EMPTY_IMAGE = torch.zeros((0, 8, 8, 3), dtype=torch.float32)
    return _EMPTY_IMAGE


def _flatten_images(values) -> list:
    """把每路图像（可能是 N 张的 batch）摊平成一张一张。"""
    flat = []
    for value in values:
        if not torch.is_tensor(value):
            continue
        if value.ndim == 3:
            flat.append(value.unsqueeze(0))
        elif value.ndim == 4:
            flat.extend(value[i].unsqueeze(0) for i in range(value.shape[0]))
    return flat


def _merge_batch(tensors: list):
    """合并成一个 batch，尺寸不一致的按第一张缩放。"""
    if not tensors:
        return None
    height, width = int(tensors[0].shape[1]), int(tensors[0].shape[2])
    merged = []
    for tensor in tensors:
        if tensor.shape[1] != height or tensor.shape[2] != width:
            tensor = torch.nn.functional.interpolate(
                tensor.permute(0, 3, 1, 2), size=(height, width), mode="bilinear", antialias=True
            ).permute(0, 2, 3, 1)
        merged.append(tensor)
    return torch.cat(merged, dim=0)


class DraftbenchPromptNode:
    """提示词输入：@ 引用接入的图 / 视频 / 音频 / 文本 / 首帧 / 尾帧。"""

    CATEGORY = "稿台"
    FUNCTION = "compose"
    RETURN_TYPES = (
        "STRING", "IMAGE", "STRING", "STRING", "IMAGE", "IMAGE",
        "IMAGE", "IMAGE", "IMAGE", "IMAGE",
    )
    RETURN_NAMES = (
        "prompt", "images", "report", "manifest", "first_frame", "last_frame",
        "图1", "图2", "图3", "图4",
    )
    DESCRIPTION = (
        "写提示词时用 @图1 / @视频1 / @音频1 / @文本1 / @首帧 / @尾帧 引用节点上接入的素材，"
        "下发前会校验编号是否存在。图1–图4 与 @图1–@图4 一一对应，可分别接给下游不同接点；"
        "images 仍是全部图像的合并 batch，首尾帧从同名口透传。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        # 控件顺序已冻结：新控件只能追加在 advanced 之后；接点不影响控件序列化
        return {
            "required": {
                "prompt": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "用 @图1 / @视频1 / @音频1 / @文本1 / @首帧 / @尾帧 引用接入的素材",
                    },
                ),
                "strict": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "label_on": "有悬空引用就报错",
                        "label_off": "悬空引用按原文保留",
                    },
                ),
            },
            "optional": {
                "first_frame": ("IMAGE", {"tooltip": "首帧图像（可选），对应 @首帧"}),
                "last_frame": ("IMAGE", {"tooltip": "尾帧图像（可选），对应 @尾帧"}),
                "advanced": ("BOOLEAN", {"default": False}),
            },
        }

    def compose(
        self,
        prompt,
        strict=False,
        first_frame=None,
        last_frame=None,
        advanced=False,
        **kwargs,
    ):
        raw = prompt or ""
        texts = [str(v) for v in _collect(kwargs, "text", None) if v is not None]
        images = _flatten_images(_collect(kwargs, "image", None))
        videos = _collect(kwargs, "video", None)
        audios = _collect(kwargs, "audio", None)

        frame_tensors = {}
        for name, value in (("first_frame", first_frame), ("last_frame", last_frame)):
            if torch.is_tensor(value) and value.ndim >= 3:
                frame_tensors[name] = value if value.ndim == 4 else value.unsqueeze(0)

        pools = {
            "image": images,
            "video": videos,
            "audio": audios,
            "text": texts,
            "first_frame": [1] if "first_frame" in frame_tensors else [],
            "last_frame": [1] if "last_frame" in frame_tensors else [],
        }
        used: dict[str, set[int]] = {key: set() for key in pools}
        missing: list[str] = []
        notes: list[str] = []

        def replace(match: re.Match) -> str:
            kind = _KIND_BY_ALIAS[match.group(1).lower()]
            digits = match.group(2)

            if kind in ("first_frame", "last_frame"):
                if pools[kind]:
                    used[kind].add(1)
                    return f"@{_LABEL[kind]}"
                missing.append(match.group(0))
                return match.group(0)

            index = int(digits) if digits else 1
            pool = pools[kind]
            if 1 <= index <= len(pool):
                used[kind].add(index)
                # 文本直接内联，其余保留规范化的 @ 记号
                return pool[index - 1] if kind == "text" else f"@{_LABEL[kind]}{index}"
            missing.append(match.group(0))
            return match.group(0)

        resolved = _REF_RE.sub(replace, raw)

        if missing:
            message = "提示词里的引用没有对应素材：" + "、".join(dict.fromkeys(missing))
            if strict:
                detail = (
                    f"已接入 图 {len(images)} / 视频 {len(videos)} / 音频 {len(audios)} / "
                    f"文本 {len(texts)} / 首帧 {'有' if pools['first_frame'] else '无'} / "
                    f"尾帧 {'有' if pools['last_frame'] else '无'}"
                )
                raise ValueError(f"{message}（{detail}）")
            notes.append(message + "，已按原文保留")

        report = self._report(images, videos, audios, texts, pools, used, missing, notes)
        if advanced:
            log("提示词素材对照：\n" + report)

        manifest = json.dumps(
            {
                "images": [f"@图{i + 1}" for i in range(len(images))],
                "image_outputs": [
                    f"图{i + 1}" for i in range(min(len(images), MAX_IMAGE_OUTPUTS))
                ],
                "videos": [f"@视频{i + 1}" for i in range(len(videos))],
                "audios": [f"@音频{i + 1}" for i in range(len(audios))],
                "texts": [f"@文本{i + 1}" for i in range(len(texts))],
                "first_frame": "@首帧" if pools["first_frame"] else None,
                "last_frame": "@尾帧" if pools["last_frame"] else None,
                "missing": list(dict.fromkeys(missing)),
            },
            ensure_ascii=False,
        )

        slots = tuple(
            images[i] if i < len(images) else _empty_image() for i in range(MAX_IMAGE_OUTPUTS)
        )
        return (
            resolved,
            _merge_batch(images),
            report,
            manifest,
            frame_tensors.get("first_frame", _empty_image()),
            frame_tensors.get("last_frame", _empty_image()),
            *slots,
        )

    # ------------------------------------------------------------------ 对照表
    @staticmethod
    def _report(images, videos, audios, texts, pools, used, missing, notes) -> str:
        counts = {"image": len(images), "video": len(videos), "audio": len(audios), "text": len(texts)}
        lines = [
            f"素材：图 {counts['image']} / 视频 {counts['video']} / 音频 {counts['audio']} / 文本 {counts['text']}"
            f" / 首帧 {'有' if pools['first_frame'] else '无'} / 尾帧 {'有' if pools['last_frame'] else '无'}"
        ]

        if images:
            lines.append(
                "图像："
                + "，".join(f"@图{i + 1} {int(t.shape[2])}x{int(t.shape[1])}" for i, t in enumerate(images))
            )
            shown = min(len(images), MAX_IMAGE_OUTPUTS)
            tail = (
                f"（超过 {MAX_IMAGE_OUTPUTS} 张的仍从 images 合并口取）"
                if len(images) > MAX_IMAGE_OUTPUTS
                else ""
            )
            lines.append(
                "透传输出：" + "，".join(f"图{i + 1} 对应 @图{i + 1}" for i in range(shown)) + tail
            )
        if videos:
            lines.append("视频：" + "，".join(f"@视频{i + 1}" for i in range(counts["video"])))
        if audios:
            lines.append("音频：" + "，".join(f"@音频{i + 1}" for i in range(counts["audio"])))
        if texts:
            lines.append("文本：" + "，".join(f"@文本{i + 1}（{len(t)} 字）" for i, t in enumerate(texts)))
        for kind, label in (("first_frame", "首帧"), ("last_frame", "尾帧")):
            if pools[kind]:
                lines.append(f"{label}：@{label} {'已引用' if used[kind] else '未引用'}")

        if not any(counts.values()) and not pools["first_frame"] and not pools["last_frame"]:
            lines.append("当前没有接入任何素材")

        for kind, label in (
            ("image", "图"),
            ("video", "视频"),
            ("audio", "音频"),
            ("text", "文本"),
        ):
            idle = [i for i in range(1, counts[kind] + 1) if i not in used[kind]]
            if idle:
                lines.append("未引用：" + "，".join(f"@{label}{i}" for i in idle))

        lines.extend(notes)
        return "\n".join(lines)


NODE_CLASS_MAPPINGS = {"DraftbenchPrompt": DraftbenchPromptNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchPrompt": "稿台 提示词 (Draftbench)"}