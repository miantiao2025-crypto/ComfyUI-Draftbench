"""节点 9：版式框（画布 → 提示词 / 标记图 / 坐标 JSON）。

原生「Create Bounding Boxes」只能吐 Ideogram 的 elements 和像素 bboxes，这两种格式
我们的网关都不认。这个节点复用同一套画布控件（前端 `BOUNDING_BOXES` 类型的编辑器，
画框、obj/text、描述、调色板都在），但输出直接对齐 OpenAI / Seedream 的用法：

- `prompt`  —— 带 `<bbox>x1 y1 x2 y2</bbox>` 标记的提示词，可接图像节点的提示词；
- `markup`  —— 与原图等大的透明覆盖层（非透明处 = 可编辑区域），接图像节点的 markup；
- `mask`    —— markup 的 alpha，配导出节点存成 PNG；
- `layout`  —— 每框的像素框 / 归一化框 / 文字 / 描述，JSON；
- `preview` —— 压暗背景上的画框示意，纯给人看；
- `images`  —— 透传给下游图像节点的参考图 batch：**接进 background 的底图排第 1 张
  （@图1）**，素材按 image / image_2 / image_3… 顺延。底图必须进模型，
  否则生成图里没有原画面的构图和背景。

也可以不画：接原生节点输出的 `bboxes`（或 elements），当纯翻译节点用。
"""

from __future__ import annotations

import torch

from ..draftbench import layout as lay
from ..draftbench.http_api import log
from ..draftbench.media import ensure_rgb, pil_to_tensor, save_preview_ui, tensor_to_pil
from ..draftbench.mentions import resolve_with_log
from .image_node import DraftbenchImageNode


def _resize_batch(tensor: torch.Tensor, height: int, width: int) -> torch.Tensor:
    """把 (N,H,W,C) 的 batch 统一缩放到 height×width；尺寸已一致就原样返回。"""
    t = tensor if tensor.ndim == 4 else tensor.unsqueeze(0)
    if int(t.shape[1]) == height and int(t.shape[2]) == width:
        return t
    scaled = torch.nn.functional.interpolate(
        t.permute(0, 3, 1, 2).float(),
        size=(height, width),
        mode="bilinear",
        antialias=True,
    ).permute(0, 2, 3, 1)
    return scaled.clamp(0.0, 1.0).to(t.dtype)


class DraftbenchLayoutNode:
    """画布画框 → `<bbox>` 提示词 + 等大透明标记图。"""

    CATEGORY = "稿台"
    FUNCTION = "build"
    NO_ADVANCED = True  # 没有「高级参数」分组
    RETURN_TYPES = ("STRING", "IMAGE", "MASK", "STRING", "IMAGE", "IMAGE")
    RETURN_NAMES = ("prompt", "markup", "mask", "layout", "preview", "images")
    DESCRIPTION = (
        "在画布上框出位置，输出带 <bbox> 标记的提示词（Seedream）和等大透明标记图（gpt-image 的 markup），"
        "让 API 模型也能按版式精准生成。也能接素材图并在提示词里 @图1 指代（素材会原样透传到下游）。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "editor_state": (
                    "BOUNDING_BOXES",
                    {
                        "default": [],
                        "tooltip": "在画布上画框：先画背景层，后画前景层。每框可设 obj / text、正文、描述和调色板",
                    },
                ),
                "width": (
                    "INT",
                    {
                        "default": 1024,
                        "min": 64,
                        "max": 16384,
                        "step": 16,
                        "tooltip": "画布宽度，也是不接背景图时标记图的像素宽",
                    },
                ),
                "height": (
                    "INT",
                    {
                        "default": 1024,
                        "min": 64,
                        "max": 16384,
                        "step": 16,
                        "tooltip": "画布高度，也是不接背景图时标记图的像素高",
                    },
                ),
            },
            "optional": {
                "background": (
                    "IMAGE",
                    {"tooltip": "可选的底图；接上后标记图与底图等大，画布尺寸自动以底图为准"},
                ),
                "bboxes": (
                    "BOUNDING_BOX",
                    {"tooltip": "可直接接原生「创建边界框」节点的 bboxes 输出，当纯翻译节点用"},
                ),
                "prompt_prefix": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "tooltip": "写在所有 <bbox> 之前的正文，比如整体的画面要求",
                    },
                ),
                "coord_mode": (
                    lay.COORD_MODES,
                    {
                        "default": lay.COORD_NORM,
                        "tooltip": "提示词里的坐标口径：归一化 0-999 是 Seedream 编辑指南的写法，绝对像素按标记图尺寸算",
                    },
                ),
                "image": (
                    "IMAGE",
                    {
                        "tooltip": "素材图（logo / 产品图 / 参考图）：接上后可在「提示词开头」里用 @图1 指代，"
                        "底图与素材都会从 images 输出透传给下游图像节点，底图排第 1 张（@图1）",
                    },
                ),
            },
        }

    def build(
        self,
        editor_state=None,
        width=1024,
        height=1024,
        background=None,
        bboxes=None,
        prompt_prefix="",
        coord_mode=lay.COORD_NORM,
        image=None,
        **kwargs,
    ):
        grid_w = max(64, int(width or 1024))
        grid_h = max(64, int(height or 1024))

        bg_pil = None
        if torch.is_tensor(background) and background.ndim >= 3 and int(background.shape[0]) > 0:
            bg_pil = tensor_to_pil(background[0])

        # 素材图：image / image_2 / image_3… 合并成一个 batch（与图像节点同一套规则）
        images = DraftbenchImageNode._merge_reference_images(image, kwargs)

        # 底图排在最前面一起透传：接进 background 的那张就是「要改的图」，
        # 模型必须看到它才能保留构图与背景。所以 @图1 = 底图，素材从 @图2 起。
        # 底图与素材尺寸常常不同（实机：底图 1920、素材 2304），必须统一到
        # 底图尺寸再拼，否则 torch.cat 直接报 size mismatch。
        if bg_pil is not None:
            bg_tensor = pil_to_tensor(bg_pil)
            bg_h, bg_w = int(bg_tensor.shape[1]), int(bg_tensor.shape[2])
            if torch.is_tensor(images) and int(images.shape[0]) > 0:
                images = ensure_rgb(images)  # 宫格这类 RGBA 素材要和底图统一通道才能 cat
                origin = tuple(int(v) for v in images.shape[1:3])
                images = _resize_batch(images, bg_h, bg_w)
                if origin != (bg_h, bg_w):
                    log(
                        f"版式框：素材 {origin[1]}x{origin[0]} 与底图 {bg_w}x{bg_h} 不一致，"
                        f"已按底图尺寸缩放后透传"
                    )
                images = torch.cat([bg_tensor, images], dim=0)
            else:
                images = bg_tensor
            log("版式框：底图已排在素材第 1 张（@图1），素材顺延到 @图2 起")

        ref_count = int(images.shape[0]) if torch.is_tensor(images) else 0

        # 「提示词开头」里的 @图N：按实际接入张数规范化，没接素材就按原文保留并提示
        prompt_prefix = resolve_with_log(prompt_prefix or "", {"图": ref_count}, log)

        # 框是按画布网格画的；标记图要跟真正要编辑的那张图等大
        target_w, target_h = (bg_pil.size if bg_pil is not None else (grid_w, grid_h))
        if bg_pil is not None and (target_w, target_h) != (grid_w, grid_h):
            log(
                f"版式框：底图 {target_w}x{target_h} 与画布 {grid_w}x{grid_h} 不一致，"
                f"框按比例折算到 {target_w}x{target_h}（标记图跟底图等大）"
            )

        canvas = editor_state if isinstance(editor_state, (list, tuple)) and len(editor_state) else None
        source = canvas if canvas is not None else bboxes
        if canvas is None and source is not None:
            log("版式框：画布为空，改用接入的 bboxes 输入")

        regions = lay.regions_from_boxes(source, grid_w, grid_h)
        if not regions:
            log("版式框：没有收到任何框，输出的提示词为空、标记图全透明")

        prompt = lay.build_prompt(regions, target_w, target_h, prompt_prefix, coord_mode)

        markup_pil = lay.render_markup(regions, target_w, target_h)
        mask = torch.from_numpy(lay.alpha_of(markup_pil))
        markup = pil_to_tensor(markup_pil)

        preview_pil = lay.fit_preview(lay.render_preview(regions, target_w, target_h, bg_pil))
        preview = pil_to_tensor(preview_pil)

        status = f"{len(regions)} 个框 · {coord_mode} · 标记图 {target_w}x{target_h}"
        if bg_pil is not None and ref_count:
            status += f" · 透传 {ref_count} 张（@图1=底图）"
        elif ref_count:
            status += f" · 透传 {ref_count} 张"
        log(f"版式框：{status}")

        ui = {
            "images": save_preview_ui(preview),
            "draftbench_status": [status],
        }
        return {
            "ui": ui,
            "result": (
                prompt,
                markup,
                mask,
                lay.layout_json(regions, target_w, target_h),
                preview,
                images,
            ),
        }


NODE_CLASS_MAPPINGS = {"DraftbenchLayout": DraftbenchLayoutNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchLayout": "稿台 版式框 (Draftbench)"}