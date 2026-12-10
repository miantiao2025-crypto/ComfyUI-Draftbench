"""版式框 → 提示词 / 标记图 / 坐标 JSON（v1.6.0）。

原生「创建边界框」节点只能吐 Ideogram 的 elements 和像素 bboxes，这两种格式我们的
OpenAI 兼容网关一个都不认。这里把同一份画布数据翻译成三种能直接喂给模型的东西：

1. `prompt`  —— 带 `<bbox>x1 y1 x2 y2</bbox>` 标记的提示词片段（Seedream 系列认这个），
   坐标可选 0~999 归一化或绝对像素；
2. `markup` —— 与原图等大的透明覆盖层（非透明处 = 可编辑区域），对应 gpt-image 的
   `markup` 字段；同时抽出 alpha 当 MASK 输出，方便再用导出节点存成 PNG；
3. `layout` —— 纯 JSON，含像素框、归一化框和每框的文字 / 描述，供其他节点或脚本复用。

画布数据本身沿用原生格式：`{x, y, width, height, metadata:{type,text,desc,palette}}`，
像素坐标；也接受原生节点输出的 elements（`bbox` 为 0~999 的 `[ymin,xmin,ymax,xmax]`）。
"""

from __future__ import annotations

import json
import os

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

COORD_NORM = "归一化 0-999"
COORD_PIXEL = "绝对像素"
COORD_MODES = [COORD_NORM, COORD_PIXEL]

# 预览长边上限，和原生节点同量级，避免大图画得慢
_PREVIEW_LONG_EDGE = 1024
_PREVIEW_DIM = 0.5
_DEFAULT_PALETTE = ["#3b82f6", "#f97316", "#22c55e", "#a855f7", "#ef4444", "#eab308"]

# 常用系统中文字体（Windows / macOS / Linux），按顺序试
_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)
_FONT_CACHE: dict[int, ImageFont.FreeTypeFont] = {}


# ---------------------------------------------------------------- 颜色 / 字体
def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    text = str(value or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        return 140, 140, 140
    try:
        return tuple(int(text[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return 140, 140, 140


def _font(size: int):
    """优先用带中文字形的系统字体，找不到再退回 PIL 默认字体（中文会变方块）。"""
    global _FONT_CACHE
    size = max(6, int(size))
    key = size
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    for path in _FONT_CANDIDATES:
        try:
            if os.path.isfile(path):
                font = ImageFont.truetype(path, size)
                _FONT_CACHE[key] = font
                return font
        except Exception:
            continue
    try:
        font = ImageFont.load_default(size)
    except Exception:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _wrap(draw, text: str, font, max_w: float) -> list[str]:
    """按空格断词；中文没有空格，单个词就比框宽时按字断开。"""
    lines: list[str] = []
    for para in str(text or "").split("\n"):
        line = ""
        for word in para.split():
            test = word if not line else line + " " + word
            if draw.textlength(test, font=font) <= max_w:
                line = test
                continue
            if line:
                lines.append(line)
            # 这个词自己就超宽：逐字塞
            if draw.textlength(word, font=font) <= max_w:
                line = word
                continue
            buf = ""
            for ch in word:
                if buf and draw.textlength(buf + ch, font=font) > max_w:
                    lines.append(buf)
                    buf = ch
                else:
                    buf += ch
            line = buf
        lines.append(line)
    return lines


# ---------------------------------------------------------------- 解析画布数据
def _meta_of(box: dict) -> dict:
    meta = box.get("metadata")
    if isinstance(meta, dict):
        return meta
    return {
        "type": box.get("type", "obj"),
        "text": box.get("text", ""),
        "desc": box.get("desc", ""),
        "palette": box.get("color_palette") or box.get("palette") or [],
    }


def _frame(data) -> list:
    """各种输入形态 → 一维的框列表。"""
    if data is None:
        return []
    if isinstance(data, str):
        text = data.strip()
        if not text:
            return []
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            return []
    if isinstance(data, dict):
        return [data]
    if not isinstance(data, (list, tuple)) or not data:
        return []
    first = data[0]
    if isinstance(first, (list, tuple)):
        return list(first)  # 原生节点输出的「一帧」
    return list(data)


def regions_from_boxes(data, width: int, height: int) -> list[dict]:
    """画布框（像素或 elements）→ [{x,y,w,h 为 0~1 的比例, type, text, desc, palette}]。"""
    w_px = max(1, int(width))
    h_px = max(1, int(height))
    regions: list[dict] = []
    for box in _frame(data):
        if not isinstance(box, dict):
            continue
        meta = _meta_of(box)
        bbox = box.get("bbox")
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            try:
                ymin, xmin, ymax, xmax = (float(v) / 1000.0 for v in bbox)
            except (TypeError, ValueError):
                continue
            x, y = min(xmin, xmax), min(ymin, ymax)
            w, h = abs(xmax - xmin), abs(ymax - ymin)
        else:
            try:
                x = float(box.get("x", 0)) / w_px
                y = float(box.get("y", 0)) / h_px
                w = float(box.get("width", 0)) / w_px
                h = float(box.get("height", 0)) / h_px
            except (TypeError, ValueError):
                continue
            if w < 0:
                x, w = x + w, -w
            if h < 0:
                y, h = y + h, -h
        x = min(max(x, 0.0), 1.0)
        y = min(max(y, 0.0), 1.0)
        w = min(max(w, 0.0), 1.0 - x)
        h = min(max(h, 0.0), 1.0 - y)
        if w <= 0.002 or h <= 0.002:
            continue
        etype = "text" if str(meta.get("type", "obj")).lower() == "text" else "obj"
        palette = [c for c in (meta.get("palette") or []) if isinstance(c, str) and c.strip()]
        regions.append(
            {
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "type": etype,
                "text": str(meta.get("text") or ""),
                "desc": str(meta.get("desc") or ""),
                "palette": palette,
            }
        )
    return regions


# ---------------------------------------------------------------- 坐标 / 提示词
def box_coords(region: dict, mode: str, width: int, height: int) -> tuple[int, int, int, int]:
    """左上右下四个坐标，按选中口输出（0~999 归一化 或 绝对像素）。"""
    x, y, w, h = region["x"], region["y"], region["w"], region["h"]

    def norm(v: float) -> int:
        return max(0, min(999, int(round(v * 999))))

    if mode == COORD_PIXEL:
        return (
            int(round(x * width)),
            int(round(y * height)),
            int(round((x + w) * width)),
            int(round((y + h) * height)),
        )
    return (norm(x), norm(y), norm(x + w), norm(y + h))


def region_label(region: dict) -> str:
    """框里写了什么就说什么：text 型的正文优先，其次描述。"""
    text = region.get("text") or ""
    desc = region.get("desc") or ""
    if region.get("type") == "text" and text:
        return f"文字「{text}」{('：' + desc) if desc else ''}"
    return desc or text


def build_prompt(regions: list[dict], width: int, height: int, prefix: str = "", mode: str = COORD_NORM) -> str:
    """每个框一行：`<bbox>x1 y1 x2 y2</bbox> 说明`。没有框时返回 prefix 原文。"""
    lines = []
    for region in regions:
        x1, y1, x2, y2 = box_coords(region, mode, width, height)
        label = region_label(region)
        line = f"<bbox>{x1} {y1} {x2} {y2}</bbox>"
        if label:
            line += " " + label
        lines.append(line)
    head = (prefix or "").strip()
    body = "\n".join(lines)
    if head and body:
        return head + "\n" + body
    return head or body


def layout_json(regions: list[dict], width: int, height: int) -> str:
    items = []
    for i, region in enumerate(regions, 1):
        x1, y1, x2, y2 = box_coords(region, COORD_PIXEL, width, height)
        nx1, ny1, nx2, ny2 = box_coords(region, COORD_NORM, width, height)
        items.append(
            {
                "index": i,
                "type": region.get("type", "obj"),
                "text": region.get("text", ""),
                "desc": region.get("desc", ""),
                "palette": region.get("palette", []),
                "bbox_px": [x1, y1, x2, y2],
                "bbox_1000": [nx1, ny1, nx2, ny2],
            }
        )
    return json.dumps(
        {"width": int(width), "height": int(height), "boxes": items}, ensure_ascii=False, indent=2
    )


# ---------------------------------------------------------------- 标记图 / 预览
def _color_of(region: dict, index: int) -> tuple[int, int, int]:
    palette = region.get("palette") or []
    if palette:
        return _hex_to_rgb(palette[0])
    return _hex_to_rgb(_DEFAULT_PALETTE[(index - 1) % len(_DEFAULT_PALETTE)])


def render_markup(regions: list[dict], width: int, height: int) -> Image.Image:
    """透明底覆盖层：框内半透明填充 + 实线边框 + 编号（非透明处即「可编辑区域」）。"""
    w = max(1, int(width))
    h = max(1, int(height))
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    fs = max(10, round(min(w, h) / 40))
    font = _font(fs)
    border = max(2, round(min(w, h) / 320))

    for i, region in enumerate(regions, 1):
        r, g, b = _color_of(region, i)
        x1 = int(round(region["x"] * w))
        y1 = int(round(region["y"] * h))
        x2 = int(round((region["x"] + region["w"]) * w))
        y2 = int(round((region["y"] + region["h"]) * h))
        draw.rectangle([x1, y1, x2, y2], fill=(r, g, b, 110), outline=(r, g, b, 255), width=border)
        # 编号画在框内左上角，避免多出框外的「可编辑区域」
        tag = str(i).zfill(2)
        tw = draw.textlength(tag, font=font)
        draw.rectangle([x1, y1, min(x1 + tw + 8, x2), min(y1 + fs + 6, y2)], fill=(r, g, b, 255))
        draw.text((x1 + 4, y1 + 2), tag, fill=(255, 255, 255, 255), font=font)
    return layer


def render_preview(regions: list[dict], width: int, height: int, background: Image.Image | None = None) -> Image.Image:
    """给人看的预览：背景压暗 + 框线 + 编号 + 描述，输出 RGB。"""
    w = max(1, int(width))
    h = max(1, int(height))
    if background is not None:
        base = background.convert("RGB").resize((w, h), Image.LANCZOS)
        base = ImageEnhance.Brightness(base).enhance(_PREVIEW_DIM)
    else:
        grey = round(_PREVIEW_DIM * 128)
        base = Image.new("RGB", (w, h), (grey, grey, grey))

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    fs = max(10, round(min(w, h) / 40))
    font = _font(fs)
    tag_font = _font(max(9, fs - 2))
    line_h = fs + 3
    border = max(2, round(min(w, h) / 320))

    for i, region in enumerate(regions, 1):
        r, g, b = _color_of(region, i)
        x1 = int(round(region["x"] * w))
        y1 = int(round(region["y"] * h))
        x2 = int(round((region["x"] + region["w"]) * w))
        y2 = int(round((region["y"] + region["h"]) * h))
        draw.rectangle([x1, y1, x2, y2], outline=(r, g, b, 255), width=border)

        tag = str(i).zfill(2)
        tw = draw.textlength(tag, font=tag_font)
        draw.rectangle([x1, y1, x1 + tw + 8, y1 + fs + 4], fill=(r, g, b, 255))
        dark = (0.299 * r + 0.587 * g + 0.114 * b) > 150
        draw.text((x1 + 4, y1 + 2), tag, fill=(0, 0, 0, 255) if dark else (255, 255, 255, 255), font=tag_font)

        body = region_label(region)
        if body and (x2 - x1) > fs * 2:
            ty = y1 + fs + 7
            for line in _wrap(draw, body, font, max(8, x2 - x1 - 10)):
                if ty > y2 - line_h:
                    break
                draw.text((x1 + 5, ty), line, fill=(255, 255, 255, 235), font=font)
                ty += line_h

    return Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")


def fit_preview(image: Image.Image, long_edge: int = _PREVIEW_LONG_EDGE) -> Image.Image:
    """预览太长时等比缩小，避免每次执行都画一张 4K 的图。"""
    w, h = image.size
    longest = max(w, h) or 1
    if longest <= long_edge:
        return image
    scale = long_edge / longest
    return image.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)


def alpha_of(image: Image.Image) -> np.ndarray:
    """取 alpha 通道 → 0~1 的 float 数组（MASK 用）。"""
    return np.asarray(image.convert("RGBA").getchannel("A"), dtype=np.float32) / 255.0