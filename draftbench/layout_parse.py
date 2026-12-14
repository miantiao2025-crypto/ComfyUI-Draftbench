"""版式坐标解析：把「CaiZidong视觉工场 版式框」的 layout JSON（以及各种手滑形态）变成框列表。

v1.7.1：这个字段是**数据输入**，不该手填。真机遇到用户往里打了 `300,300`（以为是画布尺寸），
报错却只说「不是合法 JSON」，看不出问题在哪。现在：
1. 容忍前后夹着别的文字（从第一个 `{` / `[` 开始解析）；
2. 也能吃原生画布数据（`editor_state` 数组 / 单个 `{x,y,width,height}`），画布尺寸按最大边界推断；
3. 认得出 `宽,高` / `宽x高` 这种尺寸写法，直接说清「尺寸要写在版式框节点上」；
4. 报错时把实际收到的内容开头引出来。
"""

from __future__ import annotations

import json
import re
from typing import Any

_TIDY = "\ufeff\u200b\u200c\u200d"
_SIZE_RE = re.compile(r"^\s*(\d{1,5})\s*[,xX×*]\s*(\d{1,5})\s*$")


def _head(text: str, limit: int = 120) -> str:
    body = " ".join(str(text or "").split())
    return body if len(body) <= limit else body[:limit] + "…"


def _parse_any(text: str):
    """先整体解析；失败则从第一个括号起用 raw_decode，容忍前后杂字。"""
    try:
        return json.loads(text)
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch not in "{[":
            continue
        try:
            obj, _ = decoder.raw_decode(text[i:])
            return obj
        except ValueError:
            continue
    raise ValueError


def _frames(data) -> list[dict]:
    """各种形态 → 一维框字典列表（仍用原生 {x,y,width,height,metadata} 写法）。"""
    if isinstance(data, dict):
        if isinstance(data.get("boxes"), list):
            return [b for b in data["boxes"] if isinstance(b, dict)]
        if any(k in data for k in ("bbox", "bbox_px", "bbox_1000")):
            return [data]
        if any(k in data for k in ("x", "y", "width", "height")):
            return [data]
        return []
    if isinstance(data, (list, tuple)):
        if not data:
            return []
        first = data[0]
        if isinstance(first, (list, tuple)):  # 原生节点的一「帧」
            return [b for b in first if isinstance(b, dict)]
        return [b for b in data if isinstance(b, dict)]
    return []


def _to_px(box: dict, width: int, height: int):
    bbox = box.get("bbox_px")
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        return tuple(float(v) for v in bbox)
    norm = box.get("bbox_1000")
    if isinstance(norm, (list, tuple)) and len(norm) == 4:
        if not (width and height):
            return None
        return tuple(float(norm[i]) / 1000 * (width if i % 2 == 0 else height) for i in range(4))
    bbox = box.get("bbox")
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        if not (width and height):
            return None
        # 原生素材：0~999 的 [ymin, xmin, ymax, xmax]
        ymin, xmin, ymax, xmax = (float(v) for v in bbox)
        return (
            xmin / 1000 * width,
            ymin / 1000 * height,
            xmax / 1000 * width,
            ymax / 1000 * height,
        )
    try:
        x = float(box.get("x", 0))
        y = float(box.get("y", 0))
        w = float(box.get("width", 0))
        h = float(box.get("height", 0))
    except (TypeError, ValueError):
        return None
    return (min(x, x + w), min(y, y + h), max(x, x + w), max(y, y + h))


def load_layout(raw) -> tuple[int, int, list[dict]]:
    """layout（JSON 字符串 / 已解析对象）→ (画布宽, 画布高, 框列表)，每框带 bbox_px。"""
    data = raw
    if isinstance(raw, str):
        text = raw.strip().lstrip(_TIDY).strip()
        if not text:
            raise ValueError(
                "没有版式数据：把「CaiZidong视觉工场 版式框」的「坐标JSON」输出接到 layout 上（这个框不该手填）"
            )
        size = _SIZE_RE.match(text)
        if size:
            raise ValueError(
                f"layout 收到的是「{_head(text)}」，看起来是画布尺寸，不是版式数据。\n"
                "画布宽高要在「CaiZidong视觉工场 版式框」节点上设置，这个输入只接它的「坐标JSON」输出。"
            )
        try:
            data = _parse_any(text)
        except ValueError as exc:
            raise ValueError(
                f"layout 解析不了：{exc}。收到开头是「{_head(text)}」。\n"
                "这一路只接「CaiZidong视觉工场 版式框」的「坐标JSON」输出，别手填文字。"
            ) from exc
    elif isinstance(raw, (bytes, bytearray)):
        return load_layout(raw.decode("utf-8", "ignore"))

    if isinstance(data, list) and data and isinstance(data[0], (int, float)):
        raise ValueError(
            f"layout 收到的是一个数字列表 {_head(str(data))}，不是版式数据；"
            "请接「CaiZidong视觉工场 版式框」的「坐标JSON」输出。"
        )

    declared_w = int(data.get("width") or 0) if isinstance(data, dict) else 0
    declared_h = int(data.get("height") or 0) if isinstance(data, dict) else 0

    raw_boxes = _frames(data)
    if not raw_boxes:
        raise ValueError(
            f"layout 里没有框。收到的内容开头是「{_head(json.dumps(data, ensure_ascii=False))}」。"
            "先在「CaiZidong视觉工场 版式框」里画框，再把它接到这里。"
        )

    # 画布尺寸没写全时，按框的最大边界推断（吃原生 editor_state 用得上）
    width, height = declared_w, declared_h
    if not (width and height):
        guess_w = 0.0
        guess_h = 0.0
        for box in raw_boxes:
            box_px = _to_px(box, 0, 0)
            if box_px:
                guess_w = max(guess_w, box_px[2])
                guess_h = max(guess_h, box_px[3])
        width = width or int(round(guess_w)) or 1
        height = height or int(round(guess_h)) or 1

    boxes: list[dict] = []
    for item in raw_boxes:
        meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        box_px = _to_px(item, width, height)
        if not box_px:
            continue
        x1, y1, x2, y2 = box_px
        if x2 <= x1 or y2 <= y1:
            continue
        boxes.append(
            {
                "index": len(boxes) + 1,
                "bbox": (x1, y1, x2, y2),
                "type": str(meta.get("type") or item.get("type") or "obj"),
                "text": str(meta.get("text") or item.get("text") or ""),
                "desc": str(meta.get("desc") or item.get("desc") or ""),
            }
        )

    if not boxes:
        raise ValueError("layout 里的框都没有有效尺寸（宽或高为 0），重新画一下框再运行")

    return max(1, width), max(1, height), boxes