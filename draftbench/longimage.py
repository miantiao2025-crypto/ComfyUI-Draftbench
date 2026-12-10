"""把「一张图里画的 N 连图」切开，再纵向拼成详情页长图（v1.5.15）。

切分逻辑：一张连图里相邻两格之间通常是一条贯穿全高的白缝（或近白缝）。
所以先找「整列都是背景色」的列，把连续的列聚成一条缝，再按「离等分点最近」
把缝分配给 columns-1 个分界。找不到缝就退化成等分，并在返回的说明里写清楚，
不会悄悄切歪。
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

# 一条缝最多能有多宽（占单格宽度的比例）。再宽就不是缝，是格子里的大片留白。
_MAX_SEAM_RATIO = 0.25
# 分界搜索时允许偏离等分点的比例，超过就认为这一格宽得离谱，改用兜底
_MAX_OFFSET_RATIO = 0.5
_STRICT_WHITE = 0.995  # 严格：整列全是白
_RELAX_WHITE = 0.90  # 放宽：顶部有横贯的标题条时，缝不再 100% 白


def _runs(mask: np.ndarray) -> List[Tuple[int, int]]:
    """一维布尔数组 → [(start, end)]，end 不含。"""
    out: List[Tuple[int, int]] = []
    start = None
    for i, flag in enumerate(mask):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            out.append((start, i))
            start = None
    if start is not None:
        out.append((start, len(mask)))
    return out


def _seam_candidates(image: Image.Image, tol: int, threshold: float, max_gap: int) -> List[Tuple[int, int]]:
    arr = np.asarray(image.convert("RGB"), dtype=np.uint8)
    height, width = arr.shape[:2]
    if height == 0 or width == 0:
        return []
    # 每列「接近背景色」的像素占比
    frac = (arr.min(axis=2) >= 255 - int(tol)).mean(axis=0)
    runs = []
    for start, end in _runs(frac >= threshold):
        if start <= 1 or end >= width - 1:  # 贴着画布边缘的是留白，不是格间缝
            continue
        if 1 <= end - start <= max_gap:
            runs.append((start, end))
    return runs


def plan_cuts(image: Image.Image, columns: int, tol: int = 12) -> List[Dict[str, int]]:
    """算出每个分界的切割区间。

    返回长度 columns-1 的列表，每项 {"start","end","detected"}：
    裁掉 [start, end) 就是两格之间的缝；detected=0 表示没找到缝、按等分点切。
    """
    columns = max(1, int(columns))
    width = image.width
    if columns <= 1 or width < columns * 2:
        return []

    max_gap = max(4, int(width / columns * _MAX_SEAM_RATIO))
    max_offset = max(10, int(width / columns * _MAX_OFFSET_RATIO))

    seams: List[Tuple[int, int]] = []
    for threshold in (_STRICT_WHITE, _RELAX_WHITE):
        seams = _seam_candidates(image, tol, threshold, max_gap)
        if len(seams) >= columns - 1:
            break

    expected = [width * i / columns for i in range(1, columns)]
    cuts: List[Dict[str, int]] = []
    used: set = set()
    last_end = 0
    for exp in expected:
        best = None
        best_score = None
        for idx, (start, end) in enumerate(seams):
            if idx in used:
                continue
            center = (start + end) / 2.0
            offset = abs(center - exp)
            if offset > max_offset:
                continue
            score = offset + (end - start) * 0.5  # 同样近时优先窄缝
            if best_score is None or score < best_score:
                best, best_score = idx, score
        if best is None:
            point = int(round(exp))
            point = max(point, last_end + 1)
            cuts.append({"start": point, "end": point, "detected": 0})
            last_end = point
        else:
            used.add(best)
            start, end = seams[best]
            if start <= last_end:
                point = max(last_end + 1, int(round(exp)))
                cuts.append({"start": point, "end": point, "detected": 0})
                last_end = point
                continue
            cuts.append({"start": start, "end": end, "detected": 1})
            last_end = end
    return cuts


def split_panels(image: Image.Image, cuts: List[Dict[str, int]]) -> List[Image.Image]:
    """按切割区间把图分成 len(cuts)+1 格，缝本身整段丢掉。"""
    panels: List[Image.Image] = []
    left = 0
    for cut in cuts:
        right = max(left + 1, cut["start"])
        panels.append(image.crop((left, 0, right, image.height)))
        left = max(right, cut["end"])
    panels.append(image.crop((left, 0, image.width, image.height)))
    return [p for p in panels if p.width > 0 and p.height > 0]


def stack_panels(
    panels: List[Image.Image],
    target_width: int = 0,
    gap: int = 0,
    reverse: bool = False,
    bg: Tuple[int, int, int] = (255, 255, 255),
) -> Image.Image:
    """纵向拼接。

    target_width=0 时取各格宽度的**中位数**：既不把最宽那格缩小、也不为了对齐
    最宽格把窄格放大糊（详情页最终宽度建议直接填 750 / 1080）。
    """
    if not panels:
        raise ValueError("没有可拼接的分格")
    items = list(reversed(panels)) if reverse else list(panels)

    width = int(target_width)
    if width <= 0:
        widths = sorted(p.width for p in items)
        width = widths[len(widths) // 2]
    width = max(1, width)

    resized = []
    for p in items:
        img = p.convert("RGB")
        if img.width != width:
            height = max(1, int(round(img.height * width / img.width)))
            img = img.resize((width, height), Image.LANCZOS)
        resized.append(img)

    gap = max(0, int(gap))
    total_height = sum(p.height for p in resized) + gap * (len(resized) - 1)
    canvas = Image.new("RGB", (width, max(1, total_height)), tuple(bg))
    y = 0
    for p in resized:
        canvas.paste(p, (0, y))
        y += p.height + gap
    return canvas


def compose(
    image: Image.Image,
    columns: int = 4,
    tol: int = 12,
    trim_top: int = 0,
    target_width: int = 0,
    gap: int = 0,
    reverse: bool = False,
) -> Tuple[Image.Image, Dict[str, object]]:
    """整个流程：顶部裁切 → 找缝 → 切 → 纵向拼。返回 (长图, 说明)。"""
    source = image.convert("RGB")
    trim_top = max(0, int(trim_top))
    if trim_top:
        trim_top = min(trim_top, max(0, source.height - 1))
        if trim_top:
            source = source.crop((0, trim_top, source.width, source.height))

    cuts = plan_cuts(source, columns, tol)
    panels = split_panels(source, cuts)
    canvas = stack_panels(panels, target_width, gap, reverse)

    info: Dict[str, object] = {
        "columns": len(panels),
        "cuts": [f"{c['start']}-{c['end']}" if c["detected"] else f"等分@{c['start']}" for c in cuts],
        "detected": sum(c["detected"] for c in cuts),
        "panels": [f"{p.width}x{p.height}" for p in panels],
        "trim_top": trim_top,
        "output": f"{canvas.width}x{canvas.height}",
    }
    return canvas, info


def describe(info: Dict[str, object]) -> str:
    cuts = "、".join(info.get("cuts") or []) or "无（只有一格）"
    panels = "、".join(info.get("panels") or [])
    detected = int(info.get("detected") or 0)
    total = len(info.get("cuts") or [])
    tail = "" if detected == total else f"；{total - detected} 条按等分兜底"
    return (
        f"切成 {info['columns']} 格（{panels}），分界：{cuts}{tail}"
        f"，长图 {info['output']}"
    )


def parse_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "是")
    return bool(value)


def parse_int(value, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def parse_order(value: Optional[str]) -> bool:
    """返回是否反向（从右到左）。"""
    return str(value or "").strip() in ("从右到左", "右到左", "reverse", "rtl")