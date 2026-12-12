"""节点 5：提示词输入，支持用 @ 引用节点上接入的素材。

解决的问题：多图 / 多视频 / 多音频接进来之后，提示词里要写「第一张图的衣服、第二段视频的
运镜」，靠肉眼数接点很容易数错。这里把接入的素材自动编号，写 @ 就能指代，并且在下发前
校验编号是否真实存在，避免把 @图5 发给只有 3 张图的模型。

素材编号规则（与下游视频节点提交的顺序一致）：
- 图像：按接点顺序展开，一路 batch 有多张就继续往下编号
- 视频 / 音频：按接点顺序编号
- 文本：按接点顺序编号，@文本N 会被直接内联成那段文本；没写占位符的那几段自动追加到末尾
- 首帧 / 尾帧：各只有一个，写成 @首帧 / @尾帧

本节点只负责「编号 + 校验 + 内联文本」，素材本身仍要接到下游节点；
首帧 / 尾帧额外从对应输出口透传，可以直接接到视频节点的同名接点。
"""

from __future__ import annotations

import json
import re

import torch

from ..draftbench.http_api import log
from ..draftbench.media import ensure_rgb
from .video_node import _collect

MAX_PROMPT_BOXES = 10
_PROMPT_BOX_RE = re.compile(r"^prompt_in(?:_(\d+))?$")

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
    """把每路图像（可能是 N 张的 batch）摊平成一张一张，统一成 3 通道。"""
    flat = []
    for value in values:
        if not torch.is_tensor(value):
            continue
        if value.ndim == 3:
            flat.append(ensure_rgb(value.unsqueeze(0)))
        elif value.ndim == 4:
            flat.extend(ensure_rgb(value[i].unsqueeze(0)) for i in range(value.shape[0]))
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
        "下面最多有 10 个补充提示词框，「提示词框数量」决定显示几个（默认 2）："
        "既能直接打字，也能接线，内容按顺序拼在主提示词后面，只取前 N 段。"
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
                # 放在最前面，好让「提示词框数量」压在悬空引用下面、补充提示词框上面
                "prompt_count": (
                    "INT",
                    {
                        "default": 2,
                        "min": 0,
                        "max": 10,
                        "step": 1,
                        "tooltip": "显示几个补充提示词框（0–10）。0 = 全部收起，只拼主提示词和接点；调少了框里的字还留着，调回来会恢复",
                    },
                ),
                "first_frame": ("IMAGE", {"tooltip": "首帧图像（可选），对应 @首帧"}),
                "last_frame": ("IMAGE", {"tooltip": "尾帧图像（可选），对应 @尾帧"}),
                "advanced": ("BOOLEAN", {"default": False}),
                # 最多 10 个补充提示词框：既能直接打字，又保留了接线能力
                # （接上外部文本时以连线内容为准，前端会自动收起输入框）。
                "prompt_in": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "补充提示词 1：可直接打字，也可以接线；拼在主提示词后面",
                    },
                ),
                "prompt_in_2": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "补充提示词 2：可直接打字，也可以接线；拼在提示词 1 后面",
                    },
                ),
                "prompt_in_3": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "补充提示词 3：可直接打字，也可以接线；拼在提示词 2 后面",
                    },
                ),
                "prompt_in_4": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "补充提示词 4：可直接打字，也可以接线；拼在提示词 3 后面",
                    },
                ),
                "prompt_in_5": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "补充提示词 5：可直接打字，也可以接线；拼在提示词 4 后面",
                    },
                ),
                "prompt_in_6": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "补充提示词 6：可直接打字，也可以接线；拼在提示词 5 后面",
                    },
                ),
                "prompt_in_7": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "补充提示词 7：可直接打字，也可以接线；拼在提示词 6 后面",
                    },
                ),
                "prompt_in_8": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "补充提示词 8：可直接打字，也可以接线；拼在提示词 7 后面",
                    },
                ),
                "prompt_in_9": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "补充提示词 9：可直接打字，也可以接线；拼在提示词 8 后面",
                    },
                ),
                "prompt_in_10": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "dynamicPrompts": False,
                        "tooltip": "补充提示词 10：可直接打字，也可以接线；拼在提示词 9 后面",
                    },
                ),
            },
            # 10 个框全部声明出来，「提示词框数量」只控制显示几个：调小了框收起，
            # 值仍在，后端只取前 count 段。第 11 组起前端还会按需长接点，纯接线用。
        }

    def compose(
        self,
        prompt,
        strict=False,
        first_frame=None,
        last_frame=None,
        prompt_in=None,
        prompt_count=2,
        advanced=False,
        **kwargs,
    ):
        raw = prompt or ""
        # 补充提示词：只取前「提示词框数量」段，按 框1 → 框2 → … 顺序，空段跳过。
        # 框收起来时值还留着，但不会被拼进去；数量 0 = 一段都不拼。
        count = 2 if prompt_count is None else int(prompt_count)
        limit = max(0, min(count, MAX_PROMPT_BOXES))
        pool: dict[int, object] = {}
        for key, value in kwargs.items():
            match = _PROMPT_BOX_RE.match(key)
            if not match:
                continue
            pool[int(match.group(1)) if match.group(1) else 1] = value
        if prompt_in is not None:
            pool[1] = prompt_in
        extra_segments = [
            str(pool[index]).strip()
            for index in sorted(pool)
            if index <= limit and pool[index] is not None and str(pool[index]).strip()
        ]
        if extra_segments:
            raw = "\n".join([raw.strip()] + extra_segments) if raw.strip() else "\n".join(extra_segments)

        texts = [str(v) for v in _collect(kwargs, "text", None) if v is not None]
        images = _flatten_images(_collect(kwargs, "image", None))
        videos = _collect(kwargs, "video", None)
        audios = _collect(kwargs, "audio", None)

        frame_tensors = {}
        for name, value in (("first_frame", first_frame), ("last_frame", last_frame)):
            if torch.is_tensor(value) and value.ndim >= 3:
                frame = value if value.ndim == 4 else value.unsqueeze(0)
                frame_tensors[name] = ensure_rgb(frame)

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

        # 文本接点两条路：写了 @文本N 就内联在正文里；没写的那几段按接点顺序追加到末尾。
        appended_text: list[int] = []
        if texts:
            appended_text = [
                index
                for index, value in enumerate(texts, start=1)
                if index not in used["text"] and value.strip()
            ]
            if appended_text:
                body = resolved.strip()
                segments = [texts[index - 1].strip() for index in appended_text]
                resolved = "\n".join([body] + segments) if body else "\n".join(segments)
                used["text"].update(appended_text)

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
        if appended_text:
            report += (
                "\n文本拼接："
                + "、".join(f"@文本{index}" for index in appended_text)
                + " 没写占位符，已按接点顺序追加到末尾"
            )
        if extra_segments:
            report += (
                f"\n提示词拼接：主框 + {len(extra_segments)} 段补充提示词（共 {limit} 个框），"
                f"共 {len(resolved)} 字"
            )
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
                "text_appended": [f"@文本{index}" for index in appended_text],
                "first_frame": "@首帧" if pools["first_frame"] else None,
                "last_frame": "@尾帧" if pools["last_frame"] else None,
                "prompt_parts": 1 + len(extra_segments),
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
