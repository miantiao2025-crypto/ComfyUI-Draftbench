"""节点 10：把素材图（logo / 图标 / 产品图）按版式框坐标真贴到底图上。"""

from __future__ import annotations

import json
import os
from typing import Any

import torch

from ..draftbench import text_layer
from ..draftbench.composite import (
    ALIGN_CENTER,
    ALIGN_MODES,
    FIT_COVER,
    FIT_MODES,
    KEY_MODES,
    KEY_OFF,
    alpha_from_mask,
    composite,
)
from ..draftbench.download import download_entries
from ..draftbench.http_api import log
from ..draftbench.media import output_dir, pil_to_tensor, tensor_to_pil, unique_name


def _collect_indexed(kwargs: dict, base, prefix: str = "image") -> list[tuple[int, Any]]:
    """image / image_2 / image_3… 按序号收集，返回 [(序号, 值)]（与图像节点同一套命名）。"""
    import re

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


def _collect(kwargs: dict, base) -> list:
    return [value for _, value in _collect_indexed(kwargs, base, "image")]


def _write_layer_bundle(canvas, entries: list[dict], subdir: str, stem: str, base_image=None) -> str:
    """把「底图 + 每个素材 + 每条文案」写成独立 PNG 摆到 output/<subdir>/__layers 下，返回分层描述 JSON。

    设计稿导出节点靠这份 JSON 拼出真正的多图层 PSD / AI：底图一层、每个素材一层、每条文案一层。
    `base_image` 要传**没贴过任何东西的原始底图**（不然关掉文案层，字还印在底图上）。
    """
    folder = output_dir(os.path.join(subdir or "draftbench", "__layers"))
    base_name = f"{stem}_base.png"
    base_path = os.path.join(folder, base_name)
    bottom = (base_image if base_image is not None else canvas).convert("RGBA")
    if bottom.size != canvas.size:
        bottom = bottom.resize(canvas.size, Image.LANCZOS)
    bottom.save(base_path, format="PNG")

    items: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        tile = entry["image"]
        name = f"{stem}_L{index + 1}.png"
        path = os.path.join(folder, name)
        tile.save(path, format="PNG")
        items.append({
            "name": entry.get("name") or f"素材 {index + 1}",
            "box": entry.get("box"),
            "x": int(entry.get("x", 0)),
            "y": int(entry.get("y", 0)),
            "w": tile.width,
            "h": tile.height,
            "png": path,
        })

    return json.dumps(
        {
            "version": 1,
            "width": canvas.width,
            "height": canvas.height,
            "base": base_path,
            "base_name": "底图",
            "items": items,
        },
        ensure_ascii=False,
    )


class DraftbenchCompositeNode:
    """底图 + 版式坐标 + 素材图 → 合成图。

    只做像素级贴图，不调接口：logo 用原文件，不变形、不被模型重画。
    """

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "compose"
    NO_ADVANCED = True
    RETURN_TYPES = ("IMAGE", "STRING", "STRING")
    RETURN_NAMES = ("合成图", "说明", "分层数据")
    DESCRIPTION = (
        "把素材图按「CaiZidong视觉工场 版式框」的坐标贴到底图上：版式负责留位、素材负责保真。"
        "支持多路素材、铺满/完整装入、九宫格对齐、内边距、圆角。"
        "「文案」一行一条，依次排进版式里的文字框，字号默认按框面积自适应，可指定字体 / 行距 / 字色 / 对齐；"
        "行首写 [字号=48 色=#C43E30 字体=黑体 对齐=右] 可以只改这一条。"
        "「分层数据」接给设计稿导出节点，就能导出底图、素材、文案各自独立的真图层 PSD / AI。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "base": ("IMAGE", {"tooltip": "底图：通常接「CaiZidong视觉工场 图像生成」的 image"}),
                "layout": ("STRING", {
                    "default": "",
                    "multiline": True,
                    "tooltip": "接「CaiZidong视觉工场 版式框」的「坐标JSON」输出；这是数据输入，不要手填（画布尺寸在版式框节点上设）",
                }),
            },
            "optional": {
                "image": ("IMAGE", {"tooltip": "素材图（logo / 图标 / 产品图），接多个就自动长出下一个"}),
                "fit": (FIT_MODES, {
                    "default": FIT_COVER,
                    "tooltip": "铺满框：等比放大到盖住框再裁；完整装入：整张装进框，空的地方透明",
                }),
                "align": (ALIGN_MODES, {
                    "default": ALIGN_CENTER,
                    "tooltip": "素材在框里的对齐位置；铺满时决定裁哪一边",
                }),
                "padding": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 1024,
                    "step": 1,
                    "tooltip": "内边距（像素，按底图口径）：框四边各缩进多少再贴",
                }),
                "radius": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 1024,
                    "step": 1,
                    "tooltip": "素材圆角半径（像素）；0 表示直角",
                }),
                "box_slots": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "素材贴进哪几个框：填框序号逗号分隔，如 2,4；留空 = 依次填前 N 个框",
                }),
                "save": ("BOOLEAN", {
                    "default": True,
                    "label_on": "保存合成图 开",
                    "label_off": "保存合成图 关",
                    "tooltip": "存到 ComfyUI/output 下，节点面板会出现「下载合成图」按钮",
                }),
                "filename_prefix": ("STRING", {
                    "default": "draftbench/composite",
                    "multiline": False,
                    "tooltip": "支持子目录，如 draftbench/composite",
                }),
                # ---- 以下为 v1.8.0 追加：透明通道 ----
                "alpha_mask": ("MASK", {
                    "tooltip": "第 1 张素材的透明通道：接「加载图像」的 mask 输出即可恢复 PNG 的透明（加载图像会把 alpha 丢掉）；"
                    "接上后会自动长出第 2、3 个，按序号对应 image / image_2…",
                }),
                "key_bg": (KEY_MODES, {
                    "default": KEY_OFF,
                    "tooltip": "去背景：「自动（按四角）」只抠连到边缘的底色，logo 内部白芯保留；「纯白/纯黑」全局抠，白芯也会去掉。没蒙版时用它救白底 logo",
                }),
                "key_tolerance": ("INT", {
                    "default": 12,
                    "min": 0,
                    "max": 80,
                    "step": 1,
                    "tooltip": "去背景容差：越大抠得越狠，12 差不多是「±12 级灰度」",
                }),
                # ---- 以下为 v1.11.0 追加：文案图层 ----
                "text": ("STRING", {
                    "default": "",
                    "multiline": True,
                    "tooltip": "文案：一行一条（空行忽略），第 1 条排进第 1 个「文字框」，第 2 条排第 2 个…"
                    "条内不用手动换行，长了自己按框宽折行。也可以接「CaiZidong视觉工场 文本生成」的 text 覆盖",
                }),
                "font": (text_layer.font_names(), {
                    "default": text_layer.default_font(),
                    "tooltip": "字体：只列本机真有的字体，找不到会报错（中文缺字体就会画成方块）",
                }),
                "font_size": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 1024,
                    "step": 1,
                    "tooltip": "字号（像素）：0 = 按面积自适应（把这段文字塞满框的最大字号 × 字号比例）；填正数 = 固定像素字号",
                }),
                "line_gap": ("FLOAT", {
                    "default": 1.2,
                    "min": 0.5,
                    "max": 4.0,
                    "step": 0.05,
                    "tooltip": "行距倍数：1.2 = 字号高度 ×1.2",
                }),
                "text_color": ("STRING", {
                    "default": "#FFFFFF",
                    "multiline": False,
                    "tooltip": "字色：十六进制，如 #FFFFFF / #111111",
                }),
                "text_align": (ALIGN_MODES, {
                    "default": ALIGN_CENTER,
                    "tooltip": "文字在框里的对齐：九宫格，决定字从哪边起、贴上还是贴下",
                }),
                "auto_shrink": ("BOOLEAN", {
                    "default": True,
                    "label_on": "自动缩字号 开",
                    "label_off": "自动缩字号 关",
                    "tooltip": "开着：字太大放不下就自动缩小；关掉：严格用你填的字号（超出框的部分被裁掉）",
                }),
                "font_file": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "高级：直接指定字体文件（ttf/ttc 完整路径），填了就不看「字体」下拉",
                }),
                # ---- v1.12.0：字号按面积自适应 + 比例 */
                "size_ratio": ("INT", {
                    "default": 100,
                    "min": 10,
                    "max": 200,
                    "step": 5,
                    "tooltip": "字号比例(%)：字号填 0 时，先求「把这段文字塞满这个框」的最大字号，再乘这个比例。"
                    "100 = 顶满，80 = 留点呼吸空间",
                }),
            },
        }

    def compose(
        self,
        base,
        layout="",
        image=None,
        fit=FIT_COVER,
        align=ALIGN_CENTER,
        padding=0,
        radius=0,
        box_slots="",
        save=True,
        filename_prefix="draftbench/composite",
        alpha_mask=None,
        key_bg=KEY_OFF,
        key_tolerance=12,
        text="",
        font="",
        font_size=0,
        line_gap=1.2,
        text_color="#FFFFFF",
        text_align=ALIGN_CENTER,
        auto_shrink=True,
        font_file="",
        size_ratio=100,
        **kwargs,
    ):
        if base is None:
            raise ValueError("没有底图：把「CaiZidong视觉工场 图像生成」的 image 接到 base 上")

        batch = base.unsqueeze(0) if base.ndim == 3 else base

        # 素材与蒙版都按「序号」配对：image/2/3… ↔ alpha_mask/2/3…
        mat_items = _collect_indexed(kwargs, image, "image")
        materials = [tensor_to_pil(t) for _, t in mat_items]

        mask_items = {}
        if alpha_mask is not None:
            mask_items[1] = alpha_mask
        for index, value in _collect_indexed(kwargs, None, "alpha_mask"):
            mask_items.setdefault(index, value)

        alphas: list = []
        for index, _ in mat_items:
            mask = mask_items.get(index)
            if mask is None:
                alphas.append(None)
                continue
            try:
                alphas.append(alpha_from_mask(mask))
            except Exception as exc:
                log(f"透明蒙版 {index} 解析失败，已忽略（不影响合成）：{exc}")
                alphas.append(None)

        used_masks = sum(1 for a in alphas if a is not None)
        if used_masks:
            log(f"排版合成：{used_masks} 张素材接入了透明蒙版")

        # 文案：先解析字体（找不到就立刻报错，别等到出图才发现是方块）
        # 旧工作流里没有这些控件，值会是 None，这里一律兜成默认值再往下走
        copies = text_layer.split_copies(text)
        font_size = int(font_size or 0)
        line_gap = float(line_gap or 1.2)
        text_align = text_align or ALIGN_CENTER
        shrink = True if auto_shrink is None else bool(auto_shrink)
        size_ratio = int(size_ratio or 100)
        font_path = ""
        if copies:
            font_path = text_layer.resolve_font(font, font_file)
            log(
                f"排版合成：文案 {len(copies)} 条，字体 {os.path.basename(font_path)}，"
                f"字号 {'按面积自适应' if font_size <= 0 else str(font_size) + 'px'}"
                f"（比例 {size_ratio}%）"
            )

        results = []
        infos = []
        layer_sets: list[list[dict]] = []
        base_images = []
        for i in range(batch.shape[0]):
            collected: list[dict] = []
            src_base = tensor_to_pil(batch[i])
            base_images.append(src_base)
            canvas, info = composite(
                src_base,
                layout,
                materials,
                fit=fit,
                align=align,
                padding=int(padding),
                radius=int(radius),
                slot_spec=box_slots,
                alphas=alphas,
                key_mode=key_bg,
                key_tol=int(key_tolerance),
                layers=collected,
                copy_text=text or "",
                font_path=font_path,
                font_size=font_size,
                line_gap=line_gap,
                text_color=text_color or "#FFFFFF",
                text_align=text_align,
                auto_shrink=shrink,
                size_ratio=size_ratio,
                font_file=font_file or "",
            )
            results.append(canvas)
            layer_sets.append(collected)
            infos.append(info if batch.shape[0] == 1 else f"第{i + 1}张：{info}")

        info_text = "；".join(infos)
        log(f"排版合成：{info_text}")

        previews: list[dict[str, Any]] = []
        files: list[dict[str, Any]] = []
        saved: list[str] = []
        prefix = (filename_prefix or "draftbench/composite").strip().replace("\\", "/")
        subdir = os.path.dirname(prefix)
        stem = os.path.basename(prefix) or "composite"
        if bool(save):
            folder = output_dir(subdir)
            for canvas in results:
                name = unique_name(stem, ".png")
                path = os.path.join(folder, name)
                canvas.save(path, format="PNG")
                saved.append(path)
                previews.append({"filename": name, "subfolder": subdir, "type": "output"})
            files = download_entries(saved, subdir, "png")
            log(f"合成图已保存：{saved[0]}" + (f" 等 {len(saved)} 张" if len(saved) > 1 else ""))

        # 分层数据：底图 + 每个素材各存一张 PNG，供「设计稿导出」拼成真图层
        # 跟「保存合成图」开关走：关掉就不落盘，也不给分层数据（避免悄悄写一堆文件）
        layers_json = ""
        if bool(save) and layer_sets and layer_sets[0]:
            try:
                layers_json = _write_layer_bundle(
                    results[0], layer_sets[0], subdir, stem, base_image=base_images[0]
                )
                log(f"分层数据：底图 + {len(layer_sets[0])} 层，可接「设计稿导出」导出分层 PSD / AI")
            except Exception as exc:  # 分层写不出不该让合成失败
                log(f"分层数据准备失败（合成图已正常输出）：{exc}")
        elif layer_sets and layer_sets[0]:
            log("「保存合成图」关着，本次不生成分层数据（要分层导出就把它打开）")

        tensors = [pil_to_tensor(r) for r in results]
        tensor = tensors[0] if len(tensors) == 1 else torch.cat(tensors, dim=0)

        return {
            "ui": {"images": previews, "text": saved or [info_text], "draftbench_files": files},
            "result": (tensor, info_text, layers_json),
        }


NODE_CLASS_MAPPINGS = {"DraftbenchComposite": DraftbenchCompositeNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchComposite": "CaiZidong视觉工场 排版合成"}