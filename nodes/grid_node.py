"""节点 11：CaiZidong视觉工场 宫格拼图 —— 多张图自动排成宫格，按最长边定分辨率。"""

from __future__ import annotations

import os
import re
from typing import Any

from PIL import Image

from ..draftbench.composite import FIT_CONTAIN, FIT_MODES, alpha_from_mask
from ..draftbench.grid import compose_grid, describe, pil_to_tensor_image
from ..draftbench.media import output_dir, save_preview_ui, unique_name


def _collect_indexed(kwargs: dict, base: Any, prefix: str) -> list[tuple[int, Any]]:
    merged = {k: v for k, v in kwargs.items() if v is not None}
    if base is not None:
        merged[prefix] = base
    pattern = re.compile(rf"^{prefix}(?:_(\d+))?$")
    found: list[tuple[int, Any]] = []
    for key, value in merged.items():
        match = pattern.match(key)
        if not match or value is None:
            continue
        found.append((int(match.group(1)) if match.group(1) else 1, value))
    found.sort(key=lambda pair: pair[0])
    return found


def _frames(tensor) -> list[Image.Image]:
    """IMAGE[batch] → [PIL]，保留可能是 4 通道的透明图。"""
    import numpy as np

    if tensor is None:
        return []
    arr = tensor.detach().cpu().numpy() if hasattr(tensor, "detach") else np.asarray(tensor)
    if arr.ndim == 3:
        arr = arr[None, ...]
    out = []
    for frame in arr:
        data = np.clip(frame * 255.0 + 0.5, 0, 255).astype("uint8")
        mode = "RGBA" if data.shape[-1] == 4 else "RGB"
        out.append(Image.fromarray(data, mode=mode))
    return out


def _apply_mask(image: Image.Image, alpha: Image.Image) -> Image.Image:
    """把 MASK 转出来的 alpha 贴到图上（MASK 里 1 = 透明，与 ComfyUI 一致）。"""
    if alpha.size != image.size:
        alpha = alpha.resize(image.size, Image.LANCZOS)
    rgba = image.convert("RGBA")
    rgba.putalpha(alpha)
    return rgba


def _alphas(tensor) -> list[Image.Image]:
    """MASK[batch] → 每个 batch 一张 alpha 图。"""
    import numpy as np

    if tensor is None:
        return []
    arr = tensor.detach().cpu().numpy() if hasattr(tensor, "detach") else np.asarray(tensor)
    if arr.ndim == 2:
        arr = arr[None, ...]
    return [alpha_from_mask(frame) for frame in arr]


class DraftbenchGridNode:
    """多张图 → 一张宫格图。

    只做排列和缩放，不调接口、不动颜色：几宫格按张数自动算，也可以手动指定列数；
    输出分辨率只按最长边定，另一条边跟着格子比例走；留白和间距保持透明。
    """

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "build"
    NO_ADVANCED = True
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("宫格图", "说明")
    DESCRIPTION = "把多张图自动排成宫格，只按最长边定输出分辨率，空白处保持透明。"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "long_side": ("INT", {
                    "default": 2048,
                    "min": 64,
                    "max": 8192,
                    "step": 8,
                    "tooltip": "输出图的**最长边**像素：填 2048，宽或高里较长的那条就是 2048，另一条按格子比例自动算",
                }),
            },
            "optional": {
                "image": ("IMAGE", {"tooltip": "第 1 张图，接多个会依次长出 图像 2、图像 3…"}),
                "columns": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 8,
                    "step": 1,
                    "tooltip": "列数：0 = 按张数自动（2 张并排、3 张 2×2、5 张 3×2）；填 2/3/4 就是固定几列",
                }),
                "gap": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 512,
                    "step": 1,
                    "tooltip": "格子之间的间距（像素，按输出口径）；0 = 紧贴。间距是透明的，接导出节点就是透明的缝",
                }),
                "fit": (FIT_MODES, {
                    "default": FIT_CONTAIN,
                    "tooltip": "每格怎么摆图：完整装入 = 整张塞进格子、空的地方留白（透明）；铺满裁剪 = 等比放大盖满格子再裁掉多出来的",
                }),
                "save": ("BOOLEAN", {
                    "default": True,
                    "label_on": "保存宫格图 开",
                    "label_off": "保存宫格图 关",
                    "tooltip": "存到 ComfyUI/output 下（PNG，带透明通道）",
                }),
                "filename_prefix": ("STRING", {
                    "default": "draftbench/grid",
                    "multiline": False,
                    "tooltip": "支持子目录，如 draftbench/grid",
                }),
                "mask": ("MASK", {
                    "tooltip": "第 1 张图的透明蒙版（「加载图像」的 mask 输出）；接多个会依次长出 透明蒙版 2、3…，按序号对应图像",
                }),
            },
        }

    def build(
        self,
        long_side=2048,
        image=None,
        columns=0,
        gap=0,
        fit=FIT_CONTAIN,
        save=True,
        filename_prefix="draftbench/grid",
        mask=None,
        **kwargs,
    ):
        image_items = _collect_indexed(kwargs, image, "image")
        if not image_items:
            raise ValueError("宫格拼图：没有图片。接「加载图像」或「CaiZidong视觉工场 图像生成」的 image 输出")

        mask_items = {index: value for index, value in _collect_indexed(kwargs, mask, "mask")}

        draws: list[Image.Image] = []
        for index, tensor in image_items:
            frames = _frames(tensor)
            alphas = _alphas(mask_items.get(index))
            for offset, frame in enumerate(frames):
                if alphas:
                    frame = _apply_mask(frame, alphas[offset] if offset < len(alphas) else alphas[-1])
                draws.append(frame)

        canvas, info = compose_grid(
            draws,
            long_side=long_side,
            columns=columns,
            gap=gap,
            fit=fit,
        )

        saved_path = ""
        if save:
            folder = output_dir(os.path.dirname(filename_prefix) or "draftbench")
            stem = os.path.basename(filename_prefix) or "grid"
            name = unique_name(stem, ".png")
            saved_path = os.path.join(folder, name)
            canvas.save(saved_path, format="PNG")

        line = describe(info)
        if saved_path:
            line = f"{line} → {saved_path}"
        print(f"[CaiZidong视觉工场] 宫格拼图：{line}", flush=True)

        preview = save_preview_ui(pil_to_tensor_image(canvas), "draftbench_grid")
        return {"ui": {"images": preview}, "result": (pil_to_tensor_image(canvas), line)}


NODE_CLASS_MAPPINGS = {"DraftbenchGrid": DraftbenchGridNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchGrid": "CaiZidong视觉工场 宫格拼图"}