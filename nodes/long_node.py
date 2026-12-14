"""节点 8：把一张「多连图」切开，纵向拼成详情页长图。"""

from __future__ import annotations

import os
from typing import Any

from ..draftbench.download import download_entries
from ..draftbench.http_api import log
from ..draftbench.longimage import (
    parse_int,
    parse_order,
    plan_cuts,
    split_panels,
    stack_panels,
)
from ..draftbench.media import output_dir, pil_to_tensor, tensor_to_pil, unique_name


class DraftbenchLongImageNode:
    """N 连图 → 沿竖缝切分 → 纵向拼成一张长图。纯本地处理，不调接口。"""

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "compose"
    NO_ADVANCED = True
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("长图", "说明")
    # 进来的是单张 N 连图就走「切分 + 竖拼」；进来是批次（多张独立图）时
    # 把每张都切开、面板按顺序累加，再统一竖拼——相当于顺带支持「多张竖拼」。
    DESCRIPTION = (
        "把一张图里画的 2~12 连图沿竖缝切开，纵向拼成详情页长图；"
        "输入是批次时会按批次顺序依次累加面板再拼接。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "columns": ("INT", {
                    "default": 4,
                    "min": 1,
                    "max": 12,
                    "step": 1,
                    "tooltip": "这张图横着画了几格；只有 1 格就是单纯把批次纵向拼起来",
                }),
            },
            "optional": {
                "tolerance": ("INT", {
                    "default": 12,
                    "min": 0,
                    "max": 80,
                    "step": 1,
                    "tooltip": "分界容差：一列像素要多接近纯白才算「缝」，默认 12（≥243 像素算白）",
                }),
                "trim_top": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 4096,
                    "step": 1,
                    "tooltip": "顶部裁掉多少像素，用来去掉截断的标题条；0 表示不裁",
                }),
                "target_width": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 8192,
                    "step": 1,
                    "tooltip": "统一宽度：0=自动取各格宽度的中位数；填 750 / 1080 就按详情页常见宽度缩放",
                }),
                "gap": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 400,
                    "step": 1,
                    "tooltip": "每两格之间插入的白色间距（像素），0 表示紧贴",
                }),
                "order": (["从左到右", "从右到左"], {
                    "tooltip": "面板顺序：默认按从左到右；选反向就从右往左叠",
                }),
                "save": ("BOOLEAN", {
                    "default": True,
                    "label_on": "保存长图 开",
                    "label_off": "保存长图 关",
                    "tooltip": "存到 ComfyUI/output 下，节点面板会出现「下载长图」按钮",
                }),
                "filename_prefix": ("STRING", {
                    "default": "draftbench/long",
                    "multiline": False,
                    "tooltip": "支持子目录，如 draftbench/long；会保存到 ComfyUI/output 下",
                }),
            },
        }

    def compose(
        self,
        image,
        columns=4,
        tolerance=12,
        trim_top=0,
        target_width=0,
        gap=0,
        order="从左到右",
        save=True,
        filename_prefix="draftbench/long",
    ):
        if image is None:
            raise ValueError("没有输入图像：请把「CaiZidong视觉工场 图像生成」的 image 接过来")

        batch = image.unsqueeze(0) if image.ndim == 3 else image
        columns = max(1, min(12, parse_int(columns, 4)))
        tol = max(0, min(80, parse_int(tolerance, 12)))
        trim = max(0, parse_int(trim_top, 0))
        width = max(0, parse_int(target_width, 0))
        space = max(0, parse_int(gap, 0))
        reverse = parse_order(order)

        panels = []
        reports = []
        for i in range(batch.shape[0]):
            pil = tensor_to_pil(batch[i])
            source = pil
            if trim:
                source = pil.crop((0, min(trim, max(0, pil.height - 1)), pil.width, pil.height))
            cuts = plan_cuts(source, columns, tol)
            pieces = split_panels(source, cuts)
            if not pieces:
                raise ValueError(f"第 {i + 1} 张没能切出任何一格，检查一下列数和分界容差")
            panels.extend(pieces)
            detected = sum(c["detected"] for c in cuts)
            reports.append(f"第{i + 1}张 {pil.width}x{pil.height} → {len(pieces)} 格，缝 {detected}/{len(cuts)}")

        # 面板已切好，直接拼（trim 已在上面逐张裁过，这里不再重复）
        canvas = stack_panels(panels, width, space, reverse)
        info = f"{len(reports)} 张输入，共 {len(panels)} 格，长图 {canvas.width}x{canvas.height}；" + "；".join(reports)
        log(f"长图拼接：{info}")

        previews: list[dict[str, Any]] = []
        files: list[dict[str, Any]] = []
        saved: list[str] = []
        if bool(save):
            prefix = (filename_prefix or "draftbench/long").strip().replace("\\", "/")
            subdir = os.path.dirname(prefix)
            stem = os.path.basename(prefix) or "long"
            folder = output_dir(subdir)
            name = unique_name(stem, ".png")
            path = os.path.join(folder, name)
            canvas.save(path, format="PNG")
            saved.append(path)
            previews.append({"filename": name, "subfolder": subdir, "type": "output"})
            files = download_entries([path], subdir, "png")
            log(f"长图已保存：{path}（{canvas.width}x{canvas.height}，{os.path.getsize(path) / 1024 / 1024:.1f}MB）")

        return {
            "ui": {"images": previews, "text": saved or [info], "draftbench_files": files},
            "result": (pil_to_tensor(canvas), info),
        }