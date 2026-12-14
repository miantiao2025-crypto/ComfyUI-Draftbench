"""节点 7：把带透明通道的图导出成 PSD / AI（Illustrator 可直接打开）。"""

from __future__ import annotations

import json
import os
from typing import Any

import torch
from PIL import Image

from ..draftbench.design_export import write_ai, write_ai_layered, write_psd, write_psd_layered
from ..draftbench.download import download_entries
from ..draftbench.http_api import log
from ..draftbench.media import output_dir, save_rgba_preview, tensor_with_mask_to_pil, unique_name


def _load_layer_stack(raw) -> list[dict] | None:
    """把「排版合成」给的分层 JSON 变成 [{name, image, x, y}]（底图上、素材下…按从下到上）。

    解析不出来就返回 None，导出节点退回单图层（不让分层功能把整个导出搞挂）。
    """
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
        base_path = data.get("base") or ""
        if not base_path or not os.path.isfile(base_path):
            raise ValueError(f"底图文件不存在：{base_path or '（空）'}")
        stack = [{"name": data.get("base_name") or "底图", "image": Image.open(base_path).convert("RGBA"), "x": 0, "y": 0}]
        for index, item in enumerate(data.get("items") or []):
            png = item.get("png") or ""
            if not png or not os.path.isfile(png):
                raise ValueError(f"第 {index + 1} 个素材层文件不存在：{png or '（空）'}")
            stack.append({
                "name": item.get("name") or f"素材 {index + 1}",
                "image": Image.open(png).convert("RGBA"),
                "x": int(item.get("x", 0)),
                "y": int(item.get("y", 0)),
            })
        return stack
    except Exception as exc:
        log(f"分层数据没读懂，本次按单图层导出：{exc}")
        return None


class DraftbenchExportNode:
    """透明背景图 → .psd / .ai。是输出节点，只接不保存也会被执行。"""

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "export"
    OUTPUT_NODE = True
    NO_ADVANCED = True
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("导出路径",)
    DESCRIPTION = (
        "把图像（配合透明蒙版）保存为 Photoshop 的 .psd 和 Illustrator 的 .ai，两者都保留透明通道。"
        "把「CaiZidong视觉工场 排版合成」的「分层数据」接进来，导出的就是真图层：底图一层、每个素材各一层。"
        "执行完节点面板上会出现「下载 PSD」「下载 AI」按钮，点一下直接从浏览器存到本地。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "filename_prefix": ("STRING", {
                    "default": "draftbench/design",
                    "multiline": False,
                    "tooltip": "支持子目录，如 draftbench/design；会保存到 ComfyUI/output 下",
                }),
            },
            "optional": {
                "mask": ("MASK", {"tooltip": "透明蒙版，接图像生成节点的「mask」输出；不接则整张不透明"}),
                "save_psd": ("BOOLEAN", {
                    "default": True,
                    "label_on": "保存 PSD 开",
                    "label_off": "保存 PSD 关",
                    "tooltip": "写 RGB+Alpha 的 .psd；接了分层数据就是多图层（底图 / 每个素材一层），没接就是单图层",
                }),
                "save_ai": ("BOOLEAN", {
                    "default": True,
                    "label_on": "保存 AI 开",
                    "label_off": "保存 AI 关",
                    "tooltip": ".ai 采用 PDF 兼容格式（内嵌位图 + 透明蒙版）；接了分层数据会用 PDF 图层（OCG）分开",
                }),
                "layers": ("STRING", {
                    "default": "",
                    "multiline": True,
                    "tooltip": "接「CaiZidong视觉工场 排版合成」的「分层数据」输出；接上才分图层，不接就是一张拍平图",
                }),
            },
        }

    def export(
        self,
        image,
        filename_prefix="draftbench/design",
        mask=None,
        save_psd=True,
        save_ai=True,
        layers="",
    ):
        if image is None:
            raise ValueError("没有输入图像：请把「CaiZidong视觉工场 图像生成」的 image 接过来")

        batch = image.unsqueeze(0) if image.ndim == 3 else image
        if not bool(save_psd) and not bool(save_ai):
            raise ValueError("PSD 和 AI 都关掉了，没有可保存的格式")

        prefix = (filename_prefix or "draftbench/design").strip().replace("\\", "/")
        subdir = os.path.dirname(prefix)
        stem = os.path.basename(prefix) or "design"
        folder = output_dir(subdir)

        masks = None
        if mask is not None:
            masks = mask.unsqueeze(0) if mask.ndim == 2 else mask

        stack = _load_layer_stack(layers)

        saved: list[str] = []
        psd_files: list[str] = []
        ai_files: list[str] = []
        previews: list[dict[str, Any]] = []
        for i in range(batch.shape[0]):
            m = masks[i] if (masks is not None and i < masks.shape[0]) else None
            pil = tensor_with_mask_to_pil(batch[i], m)
            layered = stack if (i == 0 and stack) else None
            name = unique_name(stem, "")
            if save_psd:
                target = os.path.join(folder, name + ".psd")
                path = write_psd_layered(target, pil, layered) if layered else write_psd(target, pil)
                saved.append(path)
                psd_files.append(path)
                log(
                    f"PSD 已保存：{path}（{pil.width}x{pil.height}，"
                    f"{len(layered) if layered else 1} 个图层，{os.path.getsize(path) / 1024 / 1024:.1f}MB）"
                )
            if save_ai:
                target = os.path.join(folder, name + ".ai")
                path = write_ai_layered(target, pil, layered) if layered else write_ai(target, pil)
                saved.append(path)
                ai_files.append(path)
                log(
                    f"AI 已保存：{path}（{pil.width}x{pil.height}，"
                    f"{len(layered) if layered else 1} 个图层，{os.path.getsize(path) / 1024 / 1024:.1f}MB）"
                )
            previews.append(save_rgba_preview(pil))

        # 前端「下载 PSD / 下载 AI」按钮读这个列表，按格式分组给两个按钮
        files = download_entries(psd_files, subdir, "psd") + download_entries(ai_files, subdir, "ai")

        return {
            "ui": {"images": previews, "text": saved, "draftbench_files": files},
            "result": ("\n".join(saved),),
        }