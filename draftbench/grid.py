"""宫格拼图：把多张图自动排成 N 宫格。

只做像素级排版，不调接口，也不碰颜色：
- 列数留 0 时按张数自动取「接近正方形」的排法（2 张 → 2×1，3 张 → 2×2，5 张 → 3×2）
- 输出分辨率只按**最长边**定，另一条边按格子比例算出来，不会硬拉伸
- 每格内按「完整装入 / 铺满裁剪」摆图，居中
- 留白和格子间距保持透明，图里自带的 alpha 原样保留
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np
from PIL import Image

from .composite import ALIGN_CENTER, FIT_CONTAIN, FIT_MODES, place

_MIN_LONG_SIDE = 64
_MAX_LONG_SIDE = 8192
_MAX_CELLS = 64  # 8×8 够用，再多就别用这个节点了


def plan_grid(count: int, columns: int = 0) -> tuple[int, int]:
    """张数 → (列数, 行数)。columns 为 0 时自动选。"""
    count = max(1, min(int(count), _MAX_CELLS))
    if columns and columns > 0:
        cols = min(int(columns), count)
    else:
        cols = min(count, max(1, int(math.ceil(math.sqrt(count)))))
    rows = int(math.ceil(count / cols))
    return cols, rows


def _split(total: int, parts: int) -> list[int]:
    """把 total 精确切成 parts 份，余数分给前面的格，边长最多差 1 像素。"""
    parts = max(1, parts)
    base = max(1, int(total) // parts)
    out = [base] * parts
    rest = int(total) - base * parts
    index = 0
    while rest > 0:
        out[index % parts] += 1
        rest -= 1
        index += 1
    return out


def _aspect_of(images: Sequence[Image.Image]) -> float:
    """格子比例取所有图的中位宽高比，避免一张怪比例把整张图带歪。"""
    ratios = []
    for img in images:
        w, h = img.size
        if w > 0 and h > 0:
            ratios.append(w / h)
    if not ratios:
        return 1.0
    ratios.sort()
    mid = ratios[len(ratios) // 2]
    return max(0.2, min(5.0, mid))


def compose_grid(
    images: Iterable,
    long_side: int = 2048,
    columns: int = 0,
    gap: int = 0,
    fit: str = FIT_CONTAIN,
) -> tuple[Image.Image, dict]:
    """多张 PIL 图 → (宫格图, 信息)。输出 RGBA，空白处透明。"""
    items = [img.convert("RGBA") for img in images if img is not None]
    if not items:
        raise ValueError("宫格拼图：没有收到任何图片，先接「加载图像」或「CaiZidong视觉工场 图像生成」的 image")

    count = min(len(items), _MAX_CELLS)
    items = items[:count]
    cols, rows = plan_grid(count, columns)

    target = max(_MIN_LONG_SIDE, min(_MAX_LONG_SIDE, int(long_side)))
    gap = max(0, min(512, int(gap)))
    aspect = _aspect_of(items)

    # 让「最长边」那一条边正好等于目标像素：先算主轴，另一轴按比例顺延
    wide = cols * aspect >= rows  # 宽是长边
    if wide:
        widths = _split(target - gap * (cols - 1), cols)
        cell_w = widths[0]
        cell_h = max(1, int(round(cell_w / aspect)))
        heights = [cell_h] * rows
    else:
        heights = _split(target - gap * (rows - 1), rows)
        cell_h = heights[0]
        cell_w = max(1, int(round(cell_h * aspect)))
        widths = [cell_w] * cols

    total_w = sum(widths) + gap * (cols - 1)
    total_h = sum(heights) + gap * (rows - 1)

    canvas = Image.new("RGBA", (total_w, total_h), (0, 0, 0, 0))

    xs = []
    cursor = 0
    for w in widths:
        xs.append(cursor)
        cursor += w + gap
    ys = []
    cursor = 0
    for h in heights:
        ys.append(cursor)
        cursor += h + gap

    for index, img in enumerate(items):
        col = index % cols
        row = index // cols
        tile = place(img, widths[col], heights[row], fit, ALIGN_CENTER, 0)
        canvas.alpha_composite(tile, (xs[col], ys[row]))

    info = {
        "count": count,
        "cols": cols,
        "rows": rows,
        "width": total_w,
        "height": total_h,
        "gap": gap,
        "mode": canvas.mode,
    }
    return canvas, info


def describe(info: dict) -> str:
    """给节点状态栏 / 日志用的一句话。"""
    return (
        f"宫格 {info['cols']}×{info['rows']}，{info['count']} 张，"
        f"{info['width']}×{info['height']}，透明底"
    )


def pil_to_tensor_image(image: Image.Image):
    """PIL → ComfyUI IMAGE（RGB / RGBA 都保留，别偷偷压成 3 通道）。"""
    import torch

    arr = np.asarray(image).astype(np.float32) / 255.0
    if arr.ndim == 2:
        arr = np.stack([arr] * 3, axis=-1)
    return torch.from_numpy(arr).unsqueeze(0)