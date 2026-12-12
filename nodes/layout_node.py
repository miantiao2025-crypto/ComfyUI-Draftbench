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
from ..draftbench.sizing import ASPECT_RATIOS, resolve_size
from .image_node import DraftbenchImageNode


def _cover_fit(image, width: int, height: int):
    """把图按「填满」缩放到 width×height 并居中裁切，返回 (新图, 是否裁切过)。

    等比缩放取较大的那个倍率，保证不出现留白；多出来的部分从中间裁掉。
    """
    src_w, src_h = image.size
    if src_w <= 0 or src_h <= 0:
        return image, False
    from PIL import Image as _PILImage

    resample = getattr(_PILImage, "LANCZOS", getattr(_PILImage, "BICUBIC", 1))
    scale = max(width / src_w, height / src_h)
    new_w = max(1, int(round(src_w * scale)))
    new_h = max(1, int(round(src_h * scale)))
    resized = image if (new_w, new_h) == (src_w, src_h) else image.resize((new_w, new_h), resample)
    if (new_w, new_h) == (width, height):
        return resized, False
    left = max(0, (new_w - width) // 2)
    top = max(0, (new_h - height) // 2)
    return resized.crop((left, top, left + width, top + height)), True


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


BG_FIT_MODES = ("裁剪", "拉伸", "留白")


def _fit_image(image, width: int, height: int, mode: str = "裁剪"):
    """按 mode 把图摆到 width×height 画布上，返回 (新图, 人类可读的说明)。

    裁剪 = 等比放大到填满后居中裁切（不变形、不留白，默认）
    拉伸 = 直接压成画布尺寸（会变形，但整张图都在）
    留白 = 等比缩到画布内、居中放置，空出来的地方填黑
    """
    src_w, src_h = image.size
    if src_w <= 0 or src_h <= 0:
        return image, ""
    from PIL import Image as _PILImage

    resample = getattr(_PILImage, "LANCZOS", getattr(_PILImage, "BICUBIC", 1))
    if (src_w, src_h) == (width, height):
        return image, ""

    if mode == "拉伸":
        return image.resize((width, height), resample), f"{src_w}x{src_h} 已拉伸压到 {width}x{height}（会变形）"

    if mode == "留白":
        scale = min(width / src_w, height / src_h)
        new_w = max(1, min(width, int(round(src_w * scale))))
        new_h = max(1, min(height, int(round(src_h * scale))))
        inner = image if (new_w, new_h) == (src_w, src_h) else image.resize((new_w, new_h), resample)
        if inner.mode not in ("RGB", "RGBA"):
            inner = inner.convert("RGB")
        fill = (0, 0, 0, 0) if inner.mode == "RGBA" else (0, 0, 0)
        canvas = _PILImage.new(inner.mode, (width, height), fill)
        canvas.paste(inner, ((width - new_w) // 2, (height - new_h) // 2))
        return canvas, f"{src_w}x{src_h} 已等比缩到 {new_w}x{new_h} 居中，四周留白"

    # 裁剪（默认）
    scale = max(width / src_w, height / src_h)
    new_w = max(1, int(round(src_w * scale)))
    new_h = max(1, int(round(src_h * scale)))
    resized = image if (new_w, new_h) == (src_w, src_h) else image.resize((new_w, new_h), resample)
    if (new_w, new_h) == (width, height):
        return resized, ""
    left = max(0, (new_w - width) // 2)
    top = max(0, (new_h - height) // 2)
    return resized.crop((left, top, left + width, top + height)), f"{src_w}x{src_h} 已等比放大填满并居中裁切（不留白）"


def _cover_fit(image, width: int, height: int):
    """兼容旧调用：按「裁剪」方式摆放。"""
    return _fit_image(image, width, height, "裁剪")


def _fit_batch(tensor: torch.Tensor, height: int, width: int, mode: str = "裁剪") -> torch.Tensor:
    """按 mode 把整个 batch 摆到 height×width；「拉伸」直接用插值，另两种逐张处理。"""
    if mode == "拉伸":
        return _resize_batch(tensor, height, width)
    t = tensor if tensor.ndim == 4 else tensor.unsqueeze(0)
    if mode == "裁剪" and (int(t.shape[1]), int(t.shape[2])) == (height, width):
        return t
    frames = []
    for i in range(int(t.shape[0])):
        pil = tensor_to_pil(t[i])
        fitted, _note = _fit_image(pil, width, height, mode)
        frames.append(pil_to_tensor(fitted.convert("RGB")))
    return torch.cat(frames, dim=0) if len(frames) > 1 else frames[0]


class DraftbenchLayoutNode:
    """画布画框 → `<bbox>` 提示词 + 等大透明标记图。"""

    CATEGORY = "稿台"
    FUNCTION = "build"
    NO_ADVANCED = True  # 没有「高级参数」分组
    RETURN_TYPES = ("STRING", "IMAGE", "MASK", "STRING", "IMAGE", "IMAGE", "STRING")
    RETURN_NAMES = ("prompt", "markup", "mask", "layout", "preview", "images", "ratio")
    DESCRIPTION = (
        "在画布上框出位置，输出带 <bbox> 标记的提示词（Seedream）和等大透明标记图（gpt-image 的 markup），"
        "让 API 模型也能按版式精准生成。画布用宽高比定形，接底图时底图按比例自适应填充；"
        "宽高比可直接接给图像节点的「宽高比」，出图尺寸与标记图一致。"
        "也能接素材图并在提示词里 @图1 指代（素材会原样透传到下游）。"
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
                        "tooltip": "旧版像素画布宽，已由「画布比例」接管；保留只为兼容旧工作流",
                    },
                ),
                "height": (
                    "INT",
                    {
                        "default": 1024,
                        "min": 64,
                        "max": 16384,
                        "step": 16,
                        "tooltip": "旧版像素画布高，已由「画布比例」接管；保留只为兼容旧工作流",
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
                "size": (
                    list(ASPECT_RATIOS),
                    {
                        "default": "1:1",
                        "tooltip": "画布宽高比：标记图、预览都按这个比例出；接底图时底图会按比例自适应（居中裁切填满）",
                    },
                ),
                "resolution": (
                    "FLOAT",
                    {
                        "default": 1.0,
                        "min": 0.25,
                        "max": 4.0,
                        "step": 0.05,
                        "tooltip": "画布像素档位：1 = 1024px 基准，与图像节点的分辨率写法一致，同档位下出图尺寸与标记图完全一致",
                    },
                ),
                "bg_fit": (
                    ["裁剪", "拉伸", "留白"],
                    {
                        "default": "裁剪",
                        "tooltip": "底图 / 素材与画布比例不一致时怎么摆放："
                                   "裁剪 = 等比放大填满后居中裁切（不留白、不变形）；"
                                   "拉伸 = 不裁不白，直接压到画布尺寸（会变形）；"
                                   "留白 = 等比缩到画布内，空出来的地方填黑",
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
        size="1:1",
        resolution=1.0,
        bg_fit="裁剪",
        **kwargs,
    ):
        grid_w = max(64, int(width or 1024))
        grid_h = max(64, int(height or 1024))

        # 画布由「宽高比 + 分辨率」决定，换算规则与图像节点完全一致（1K = 1024 基准、按面积等比）。
        # 因此同一个比例 + 同一档分辨率下，标记图尺寸和出图尺寸是同一个数。
        canvas_text = resolve_size(size, resolution)
        if canvas_text:
            canvas_w, canvas_h = (int(v) for v in canvas_text.split("x"))
            log(f"版式框：画布 {size} @ {float(resolution):g}K → {canvas_w}x{canvas_h}")
        else:
            canvas_w, canvas_h = grid_w, grid_h
            log(f"版式框：画布比例「{size}」认不出，沿用像素画布 {canvas_w}x{canvas_h}")

        bg_pil = None
        fit_mode = str(bg_fit).strip() if str(bg_fit).strip() in BG_FIT_MODES else "裁剪"
        if torch.is_tensor(background) and background.ndim >= 3 and int(background.shape[0]) > 0:
            src_pil = tensor_to_pil(background[0])
            bg_pil, note = _fit_image(src_pil, canvas_w, canvas_h, fit_mode)
            if note:
                log(f"版式框：底图 {note}｜画布 {canvas_w}x{canvas_h}｜适配「{fit_mode}」")

        # 素材图：image / image_2 / image_3… 合并成一个 batch（与图像节点同一套规则）
        images = DraftbenchImageNode._merge_reference_images(image, kwargs)

        # 底图排在最前面一起透传：接进 background 的那张就是「要改的图」，
        # 模型必须看到它才能保留构图与背景。所以 @图1 = 底图，素材从 @图2 起。
        # 底图已按画布比例裁好，素材统一缩到画布尺寸，否则 torch.cat 直接报 size mismatch。
        if bg_pil is not None:
            bg_tensor = pil_to_tensor(bg_pil)
            if torch.is_tensor(images) and int(images.shape[0]) > 0:
                images = ensure_rgb(images)  # 宫格这类 RGBA 素材要和底图统一通道才能 cat
                origin = tuple(int(v) for v in images.shape[1:3])
                images = _fit_batch(images, canvas_h, canvas_w, fit_mode)
                if origin != (canvas_h, canvas_w):
                    log(
                        f"版式框：素材 {origin[1]}x{origin[0]} 与画布 {canvas_w}x{canvas_h} 不一致，"
                        f"已按适配「{fit_mode}」摆好后透传"
                    )
                images = torch.cat([bg_tensor, images], dim=0)
            else:
                images = bg_tensor
            log("版式框：底图已排在素材第 1 张（@图1），素材顺延到 @图2 起")

        ref_count = int(images.shape[0]) if torch.is_tensor(images) else 0

        # 「提示词开头」里的 @图N：按实际接入张数规范化，没接素材就按原文保留并提示
        prompt_prefix = resolve_with_log(prompt_prefix or "", {"图": ref_count}, log)

        # 标记图、预览、坐标全部按画布尺寸出，框按画布网格折算
        target_w, target_h = canvas_w, canvas_h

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

        status = f"{len(regions)} 个框 · {coord_mode} · 画布 {size} → {target_w}x{target_h}"
        if bg_pil is not None and ref_count:
            status += f" · 透传 {ref_count} 张（@图1=底图）"
        elif ref_count:
            status += f" · 透传 {ref_count} 张"
        log(f"版式框：{status}")

        ui = {
            "images": save_preview_ui(preview),
            "draftbench_status": [status],
        }
        # 宽高比原样输出：接到图像节点的「宽高比」上，两边比例就不会各说各话
        ratio_out = str(size).strip() if str(size).strip() in ASPECT_RATIOS else ""
        return {
            "ui": ui,
            "result": (
                prompt,
                markup,
                mask,
                lay.layout_json(regions, target_w, target_h),
                preview,
                images,
                ratio_out,
            ),
        }


NODE_CLASS_MAPPINGS = {"DraftbenchLayout": DraftbenchLayoutNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchLayout": "稿台 版式框 (Draftbench)"}