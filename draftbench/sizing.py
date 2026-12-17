"""尺寸换算：宽高比 + 分辨率 → 实际请求用的 宽x高。

规则（v1.5.12 起）
- **宽高比优先**：只有宽高比选了「自定义」时，`自定义宽` / `自定义高` 才生效；
  选了 1:1、3:4 这类预设比例时，自定义宽高一律忽略（只写进日志）
- 分辨率以 1K = 1024px 为基准，按**面积**等比缩放，保证不同宽高比的总像素量一致
- 最终宽高各自取最近的 16 的倍数（网格对齐），下限 256
- 兼容旧工作流：size 直接是 "1024x1536" 时按显式尺寸处理
"""

from __future__ import annotations

import math
import re

BASE_PX = 1024.0
GRID = 16
MIN_SIDE = 256

# 用户下拉框里的档位，键必须与 INPUT_TYPES 里的选项完全一致
ASPECT_RATIOS: dict[str, tuple[int, int]] = {
    "1:1": (1, 1),
    "3:4": (3, 4),
    "9:16": (9, 16),
    "9:21": (9, 21),
    "4:3": (4, 3),
    "16:9": (16, 9),
    "21:9": (21, 9),
}

CUSTOM = "自定义"
_SIZE_RE = re.compile(r"^\s*(\d+)\s*[x×*]\s*(\d+)\s*$", re.IGNORECASE)


def snap(value: float) -> int:
    """取最近的 16 的倍数，且不小于 MIN_SIDE。"""
    snapped = int(round(float(value) / GRID)) * GRID
    return max(MIN_SIDE, snapped)


def parse_size_text(text: str) -> tuple[int, int] | None:
    match = _SIZE_RE.match(text or "")
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def custom_pixels(custom_size: str = "", custom_width: int = 0, custom_height: int = 0):
    """自定义尺寸的取值：宽 / 高分开填 > 老的单行文本。

    返回 (宽, 高) 或 None（表示没有自定义）。只填一边视为填错，直接报错。
    """
    width = int(custom_width or 0)
    height = int(custom_height or 0)
    if width > 0 and height > 0:
        return width, height
    if width > 0 or height > 0:
        raise ValueError(
            f"自定义宽 / 高要同时填写，当前只填了{'宽' if width > 0 else '高'}"
            "（另一边留空或为 0）"
        )
    return parse_size_text(custom_size)


def resolve_size(
    size: str,
    resolution: float = 1.0,
    custom_size: str = "",
    custom_width: int = 0,
    custom_height: int = 0,
) -> str:
    """返回 "宽x高"；返回空串表示不向上游发送 size 字段（auto）。

    优先级：宽高比 =「自定义」时用自定义宽高 > 显式 "宽x高" 文本 > 预设比例 + 分辨率。
    选了预设比例时自定义宽高不生效。
    """
    raw = str(size or "").strip()

    # 1) 自定义：只有宽高比选了「自定义」才读下面两个框
    if raw == CUSTOM:
        custom = custom_pixels(custom_size, custom_width, custom_height)
        if not custom:
            raise ValueError(
                "宽高比选了「自定义」，请把「自定义宽」「自定义高」都填上，例如 1280 和 720"
            )
        w, h = custom
        return f"{snap(w)}x{snap(h)}"

    # 2) 旧工作流 / 显式尺寸直传
    explicit = parse_size_text(raw)
    if explicit:
        w, h = explicit
        return f"{snap(w)}x{snap(h)}"

    if raw.lower() == "auto" or not raw:
        return ""

    # 3) 预设比例：按面积等比换算（此时自定义宽高被忽略）
    ratio = ASPECT_RATIOS.get(raw)
    if ratio is None:
        # 兜底：认不出来就不发 size，交给服务端默认值，避免直接报错
        return ""

    k = float(resolution)
    if k <= 0:
        raise ValueError(f"分辨率必须大于 0，当前为 {k}")

    rw, rh = ratio
    base = BASE_PX * k
    area = base * base
    width = math.sqrt(area * rw / rh)
    height = math.sqrt(area * rh / rw)
    return f"{snap(width)}x{snap(height)}"


def ignored_custom(size_or_aspect: str, custom_width: int = 0, custom_height: int = 0, custom_size: str = "") -> str:
    """自定义宽高填了、但宽高比不是「自定义」时，返回一句提示；否则空串。"""
    raw = str(size_or_aspect or "").strip()
    if raw == CUSTOM:
        return ""
    has_any = int(custom_width or 0) > 0 or int(custom_height or 0) > 0 or bool((custom_size or "").strip())
    if not has_any:
        return ""
    return f"宽高比是「{raw or 'auto'}」，自定义宽 {int(custom_width or 0)} / 高 {int(custom_height or 0)} 不生效（只有选「自定义」时才用）"


# ---------------------------------------------------------------- 视频尺寸
# 视频按「短边」定档，这是行业惯例：720p 即短边 720，16:9 得 1280x720。
RESOLUTION_SHORT_SIDE: dict[str, int] = {
    "480p": 480,
    "720p": 720,
    "1080p": 1080,
    "2k": 1440,
    "4k": 2160,
}
MAX_SIDE = 7680  # 8K，超过这个数上游基本都拒，先兜住


def snap_even(value: float) -> int:
    """视频只要求偶数边长（H.264 编码约束），1080 这种标准档位不能被凑成 1088。"""
    snapped = int(round(float(value) / 2.0)) * 2
    return max(MIN_SIDE, snapped)


def resolve_video_size(
    aspect: str = "16:9",
    resolution: str = "720p",
    custom_size: str = "",
    custom_width: int = 0,
    custom_height: int = 0,
) -> str:
    """宽高比 + 分辨率档位 → "宽x高"（偶数边长）。

    优先级：宽高比 =「自定义」时用自定义宽高 > 旧工作流里存进分辨率的 "宽x高" > 比例 + 档位。
    选了 480p / 720p 这类档位时，自定义宽高不生效。
    返回空串表示不发送 size 字段。
    """
    raw_aspect = str(aspect or "").strip()
    raw_res = str(resolution or "").strip()

    if raw_aspect == CUSTOM:
        explicit = custom_pixels(custom_size, custom_width, custom_height)
        if not explicit:
            raise ValueError(
                "宽高比选了「自定义」，请把「自定义宽」「自定义高」都填上，例如 1280 和 720"
            )
        w, h = explicit
        return f"{min(MAX_SIDE, snap_even(w))}x{min(MAX_SIDE, snap_even(h))}"

    # 旧工作流：size 里存的是 "1280x720"
    legacy = parse_size_text(raw_res)
    if legacy:
        w, h = legacy
        return f"{min(MAX_SIDE, snap_even(w))}x{min(MAX_SIDE, snap_even(h))}"

    if raw_aspect.lower() == "auto" or raw_res.lower() == "auto":
        return ""

    ratio = ASPECT_RATIOS.get(raw_aspect)
    if ratio is None:
        return ""

    short = RESOLUTION_SHORT_SIDE.get(raw_res)
    if short is None:
        raise ValueError(f"未知的分辨率档位：{raw_res}，可用 480p / 720p / 1080p / 2k / 4k")

    rw, rh = ratio
    if rw <= rh:  # 竖屏或方屏：短边是宽
        width = float(short)
        height = short * rh / rw
    else:  # 横屏：短边是高
        height = float(short)
        width = short * rw / rh
    return f"{min(MAX_SIDE, snap_even(width))}x{min(MAX_SIDE, snap_even(height))}"