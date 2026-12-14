"""文案图层（v1.11.0 / v1.12.0）：把「文字」按版式里的文字框渲染成透明底图块。

为什么用位图文字层：PSD 的真文字层（TySh）要写 Photoshop 的私有引擎数据，
字体缺失时会掉字或换字体。位图层的取舍是「打开就是原样、绝不跑版」，代价是不能在 PS 里改字。

定位靠「CaiZidong视觉工场 版式框」里的 `type=text` 框：第 N 条文案进第 N 个文字框，
框就是它的排版区域，换行、居中、缩字号都在这个框里算。

v1.12.0：
1. 字号「按面积自适应」——不再从框高 60% 起算，而是直接求出「把这段文字塞满这个框」的最大字号，
   再用 `字号比例` 缩放，所以框大则字大、字多则字小，短标题不会被框高限制住；
2. 行首标记 `[字号=48 色=#C43E30 字体=黑体 对齐=右] 正文`，一条文案可以单独调排版。
"""

from __future__ import annotations

import os
import re
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

# 候选字体：名称 → 可能的文件名（按顺序找第一个存在的）
_FONT_FILES = {
    "微软雅黑": ["msyh.ttc", "msyh.ttf"],
    "微软雅黑 粗体": ["msyhbd.ttc", "msyhbd.ttf"],
    "微软雅黑 细体": ["msyhl.ttc"],
    "黑体": ["simhei.ttf"],
    "宋体": ["simsun.ttc", "simsun.ttf"],
    "等线": ["Deng.ttf"],
    "思源黑体": ["SourceHanSansSC-Regular.otf", "SourceHanSansCN-Regular.otf", "NotoSansCJK-Regular.ttc"],
    "苹方": ["PingFang.ttc"],
    "文泉驿微米黑": ["wqy-microhei.ttc"],
    "DejaVu Sans": ["DejaVuSans.ttf"],
}

DEFAULT_FONT = "微软雅黑"
_MIN_SIZE = 6
_MAX_SIZE = 1024


def _font_dirs() -> list[str]:
    dirs = []
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    dirs.append(os.path.join(windir, "Fonts"))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(os.path.join(local, "Microsoft", "Windows", "Fonts"))
    dirs += ["/System/Library/Fonts", "/Library/Fonts", "/usr/share/fonts", os.path.expanduser("~/.fonts")]
    return [d for d in dirs if os.path.isdir(d)]


@lru_cache(maxsize=1)
def _index() -> dict[str, str]:
    """字体名 → 实际文件路径（只收本机真有的）。"""
    found: dict[str, str] = {}
    dirs = _font_dirs()
    for name, files in _FONT_FILES.items():
        for filename in files:
            for folder in dirs:
                path = os.path.join(folder, filename)
                if os.path.isfile(path):
                    found[name] = path
                    break
            if name in found:
                break
    return found


def font_names() -> list[str]:
    """下拉里能选的字体（本机存在的）；一个都没有时给个占位，避免 combo 为空。"""
    names = list(_index().keys())
    return names or [DEFAULT_FONT]


def default_font() -> str:
    names = font_names()
    return DEFAULT_FONT if DEFAULT_FONT in names else names[0]


def resolve_font(name: str = "", font_file: str = "") -> str:
    """字体名 / 手填路径 → 真实字体文件。找不到就报错并列出可选的（不静默画方块）。"""
    custom = (font_file or "").strip().strip('"').strip("'")
    if custom:
        if os.path.isfile(custom):
            return custom
        # 只给了文件名（比如 simhei.ttf），去字体目录里找
        for folder in _font_dirs():
            path = os.path.join(folder, custom)
            if os.path.isfile(path):
                return path
        raise ValueError(
            f"「字体文件」里填的 {custom} 找不到。要么填完整路径（如 C:\\Windows\\Fonts\\simhei.ttf），要么留空改用「字体」下拉。"
        )

    index = _index()
    key = (name or "").strip() or default_font()
    if key in index:
        return index[key]
    raise ValueError(
        f"字体「{key}」在本机没找到（中文会被画成方块，所以这里直接报错）。"
        f"可用字体：{'、'.join(index) or '无'}；也可以把「字体文件」填成 ttf/ttc 的完整路径。"
    )


def parse_color(value: str, fallback=(255, 255, 255)) -> tuple[int, int, int]:
    """`#FFFFFF` / `FFFFFF` / `#FFF` → (r, g, b)；解析不了就用兜底色。"""
    text = str(value or "").strip().lstrip("#").strip()
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        return fallback
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except ValueError:
        return fallback


def _open(path: str, size: int) -> ImageFont.FreeTypeFont:
    size = max(_MIN_SIZE, min(_MAX_SIZE, int(size)))
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        # ttc 合集里的非首个字面偶尔要指定 index，逐个别名试一遍
        for index in (0, 1, 2):
            try:
                return ImageFont.truetype(path, size, index=index)
            except OSError:
                continue
    raise ValueError(f"字体文件打不开：{path}")


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    try:
        return float(draw.textlength(text, font=font))
    except Exception:  # 老 Pillow 兜底
        box = font.getbbox(text)
        return float(box[2] - box[0])


def _is_word_char(ch: str) -> bool:
    return ch.isascii() and (ch.isalnum() or ch in "-_'")


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: float) -> list[str]:
    """按框宽折行：中日韩逐字断，英文尽量整词断（找不到空格才硬断）。"""
    lines: list[str] = []
    current = ""
    width = 0.0
    for ch in text:
        if ch == "\n":
            lines.append(current)
            current, width = "", 0.0
            continue
        cw = _text_width(draw, ch, font)
        if current and width + cw > max_w:
            cut = -1
            if _is_word_char(ch):
                for i in range(len(current) - 1, max(-1, len(current) - 24), -1):
                    if current[i] == " ":
                        cut = i
                        break
            if cut > 0:
                lines.append(current[:cut])
                current = current[cut + 1:]
            else:
                lines.append(current)
                current = ""
            width = _text_width(draw, current, font)
        current += ch
        width += cw
    lines.append(current)
    return lines


def _metrics(draw: ImageDraw.ImageDraw, body: str, font, box_w, gap):
    """折行 + 量尺寸：返回 (行列表, 最宽一行, 行高, 总高)。"""
    lines = _wrap(draw, body, font, box_w)
    ascent, descent = font.getmetrics()
    line_h = max(1, int(round((ascent + descent) * gap)))
    widest = max((_text_width(draw, ln, font) for ln in lines), default=0.0)
    return lines, widest, line_h, line_h * len(lines)


def _fit_size(draw, body: str, font_path: str, box_w: int, box_h: int, gap: float) -> int:
    """二分求出「整段正好塞进框」的最大字号（按面积自适应就靠它）。

    上限取框高：再大也放不下一行，没必要往上试；下限是 6px。
    """
    lo, hi = _MIN_SIZE, max(_MIN_SIZE, int(box_h))
    best = _MIN_SIZE
    while lo <= hi:
        mid = (lo + hi) // 2
        font = _open(font_path, mid)
        _, widest, _, total_h = _metrics(draw, body, font, box_w, gap)
        if widest <= box_w and total_h <= box_h:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def render_text(
    text: str,
    box_w: int,
    box_h: int,
    font_path: str,
    font_size: int = 0,
    line_gap: float = 1.2,
    color=(255, 255, 255),
    align: str = "居中",
    auto_shrink: bool = True,
    size_ratio: int = 100,
) -> tuple[Image.Image, dict]:
    """把一条文案渲染成 box_w×box_h 的透明底图块。

    `font_size` 为 0 时**按面积自适应**：求「塞满这个框」的最大字号，再乘 `size_ratio`（%）。
    填正数则是固定像素字号，`auto_shrink` 开着才在放不下时缩小。
    返回 (图块, 排版信息)，信息里有实际字号、行数，方便日志里说清发生了什么。
    """
    box_w = max(1, int(box_w))
    box_h = max(1, int(box_h))
    gap = max(0.5, min(4.0, float(line_gap or 1.2)))
    ratio = max(10, min(200, int(size_ratio or 100)))

    tile = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    body = str(text or "")
    if not body.strip():
        return tile, {"size": 0, "lines": 0}

    draw = ImageDraw.Draw(tile)

    if int(font_size) > 0:
        size = max(_MIN_SIZE, min(_MAX_SIZE, int(font_size)))
        if auto_shrink:
            while size > _MIN_SIZE:
                font = _open(font_path, size)
                _, widest, _, total_h = _metrics(draw, body, font, box_w, gap)
                if widest <= box_w and total_h <= box_h:
                    break
                size = max(_MIN_SIZE, size - max(1, size // 12))
    else:
        fitted = _fit_size(draw, body, font_path, box_w, box_h, gap)
        size = max(_MIN_SIZE, min(_MAX_SIZE, int(round(fitted * ratio / 100.0))))

    font = _open(font_path, size)
    lines, _, line_h, total_h = _metrics(draw, body, font, box_w, gap)

    top = _vertical_offset(align, box_h, total_h)
    for index, line in enumerate(lines):
        if not line:
            continue
        line_w = _text_width(draw, line, font)
        left = _horizontal_offset(align, box_w, line_w)
        draw.text((left, top + index * line_h), line, font=font, fill=tuple(color) + (255,))

    return tile, {"size": size, "lines": len(lines), "ratio": ratio}


def _vertical_offset(align: str, box_h: int, total_h: int) -> int:
    if align in ("上", "左上", "右上"):
        return 0
    if align in ("下", "左下", "右下"):
        return max(0, box_h - total_h)
    return max(0, (box_h - total_h) // 2)


def _horizontal_offset(align: str, box_w: int, line_w: float) -> int:
    if align in ("左", "左上", "左下"):
        return 0
    if align in ("右", "右上", "右下"):
        return max(0, int(round(box_w - line_w)))
    return max(0, int(round((box_w - line_w) / 2)))


def split_copies(raw: str) -> list[str]:
    """文案框 → 一条一条。一行一条，空行忽略。"""
    return [line.strip() for line in str(raw or "").splitlines() if line.strip()]


# ---------------------------------------------------------------- 行首标记（v1.12.0）
ALIGN_VALUES = ("左上", "上", "右上", "左", "居中", "右", "左下", "下", "右下")

_MARK_RE = re.compile(r"^\s*\[([^\[\]\n]{1,60})\]\s*")
_KEY_ALIASES = {
    "字号": "size",
    "size": "size",
    "色": "color",
    "颜色": "color",
    "color": "color",
    "字体": "font",
    "font": "font",
    "对齐": "align",
    "align": "align",
    "行距": "gap",
    "gap": "gap",
}
_HEX_RE = re.compile(r"^#?[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$")
_PX_RE = re.compile(r"px$", re.I)
_SIZE_RE = re.compile(r"^(\d+)(?:px)?$", re.I)
_TOKEN_RE = re.compile(r'[^\s"=]+="[^"]*"|"[^"]*"|[^\s"]+')


def _strip_quotes(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1].strip()
    return text


def _token_kind(token: str) -> tuple[str, object] | None:
    """一个标记词 → (键, 值)；认不出返回 None。

    值可以带引号把空格包进来，比如 `[字体="微软雅黑 粗体"]`。
    """
    body = token.strip()
    if not body:
        return None
    for sep in ("=", "：", ":"):
        if sep in body:
            key, _, value = body.partition(sep)
            key = _KEY_ALIASES.get(key.strip().lower()) or _KEY_ALIASES.get(key.strip())
            value = _strip_quotes(value)
            if not key or not value:
                return None
            if key == "size":
                try:
                    return ("size", int(_PX_RE.sub("", value).strip()))
                except ValueError:
                    return None
            if key == "gap":
                try:
                    return ("gap", float(value))
                except ValueError:
                    return None
            if key == "align":
                return ("align", value) if value in ALIGN_VALUES else None
            return (key, value)
    body = _strip_quotes(body)
    size = _SIZE_RE.match(body)
    if size:
        return ("size", int(size.group(1)))
    if _HEX_RE.match(body):
        return ("color", body if body.startswith("#") else "#" + body)
    if body in ALIGN_VALUES:
        return ("align", body)
    if body in _index():
        return ("font", body)
    return None


def parse_line(line: str) -> tuple[str, dict]:
    """一行文案 → (去掉标记的正文, {size/color/font/align/gap})。

    只认**行首**的 `[...]`，且 `]` 要在 60 字内；里面至少有一个词能认出来才当标记，
    否则原样当正文（所以 `[新品] 春日限定` 这种正文不会被吃掉）。
    """
    text = str(line or "").strip()
    if not text.startswith("["):
        return text, {}
    match = _MARK_RE.match(text)
    if not match:
        return text, {}
    opts: dict = {}
    raw_marks = match.group(1).replace("，", " ").replace(",", " ")
    for token in _TOKEN_RE.findall(raw_marks):
        got = _token_kind(token)
        if not got:
            continue
        key, value = got
        opts[key] = value
    if not opts:
        return text, {}
    body = text[match.end():].strip()
    return body, opts