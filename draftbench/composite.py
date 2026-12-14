"""排版合成：把素材图按版式框的坐标真贴到底图上（v1.7.0）。

为什么不让模型直接画 logo：任何生图模型都还原不准一个具体商标，边角会被重画。
所以分工是——框只负责「预留位置」，品牌资产用原文件按像素贴上去。

坐标来源是「CaiZidong视觉工场 版式框」的 `layout` JSON（`bbox_px` 为画布像素坐标）。
底图尺寸与版式画布不一致时按比例折算，保证相对位置不变。
解析与容错都在 `layout_parse.load_layout` 里（v1.7.1 拆出去，出错时能说清收到了什么）。
"""

from __future__ import annotations

from typing import Iterable

from PIL import Image, ImageChops, ImageDraw

from . import text_layer
from .layout_parse import load_layout  # noqa: F401  （对外仍可按 composite.load_layout 取用）

FIT_COVER = "铺满框（裁剪）"
FIT_CONTAIN = "完整装进框（留白）"
FIT_MODES = [FIT_COVER, FIT_CONTAIN]

ALIGN_CENTER = "居中"
ALIGN_MODES = ["左上", "上", "右上", "左", ALIGN_CENTER, "右", "左下", "下", "右下"]

# 九宫格 → 归一化锚点（0=左/上，1=右/下）
_ANCHORS = {
    "左上": (0.0, 0.0),
    "上": (0.5, 0.0),
    "右上": (1.0, 0.0),
    "左": (0.0, 0.5),
    "居中": (0.5, 0.5),
    "右": (1.0, 0.5),
    "左下": (0.0, 1.0),
    "下": (0.5, 1.0),
    "右下": (1.0, 1.0),
}


# ---------------------------------------------------------------- 透明通道
KEY_OFF = "不处理"
KEY_AUTO = "自动（按四角）"
KEY_WHITE = "纯白"
KEY_BLACK = "纯黑"
KEY_MODES = [KEY_OFF, KEY_AUTO, KEY_WHITE, KEY_BLACK]

_MAX_KEY_PX = 3_000_000  # 超过这个像素量不做连通填充（太慢），只提示改用蒙版


def alpha_from_mask(mask) -> Image.Image:
    """ComfyUI 的 MASK（1=透明）→ alpha 通道（255=不透明）。

    顺手兼容 0-255 的图（PIL "L" / uint8 数组）：最大值超过 1 就按 255 归一。
    """
    import numpy as np

    arr = np.asarray(mask, dtype=np.float32)
    while arr.ndim > 2:  # (B,H,W) / (B,H,W,1) → (H,W)
        arr = arr[0]
    if arr.size and float(arr.max()) > 1.5:
        arr = arr / 255.0
    arr = np.clip(1.0 - arr, 0.0, 1.0)
    return Image.fromarray((arr * 255.0).round().astype("uint8"), mode="L")


def apply_alpha(img: Image.Image, alpha: Image.Image) -> Image.Image:
    """把外部 alpha 通道合进素材（和素材自带的 alpha 取较不透明的一方也不对，直接替换）。"""
    out = img.convert("RGBA")
    if alpha.size != out.size:
        alpha = alpha.resize(out.size, Image.LANCZOS)
    out.putalpha(alpha)
    return out


def _corner_pixels(rgb: Image.Image) -> list[tuple[int, int, int]]:
    w, h = rgb.size
    px = rgb.load()
    return [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]


def _diff(a, b) -> int:
    return max(abs(int(a[i]) - int(b[i])) for i in range(3))


def _border_connected(rgb: Image.Image, target, tol: int):
    """从图像边框出发，找出「和边框连通、且颜色接近 target」的像素（返回 bool 数组）。"""
    import numpy as np
    from collections import deque

    arr = np.asarray(rgb, dtype=np.int16)
    h, w, _ = arr.shape
    match = np.abs(arr - np.asarray(target, dtype=np.int16)).max(axis=2) <= tol

    seen = np.zeros((h, w), dtype=bool)
    queue = deque()

    for x in range(w):
        for y in (0, h - 1):
            if match[y, x] and not seen[y, x]:
                seen[y, x] = True
                queue.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if match[y, x] and not seen[y, x]:
                seen[y, x] = True
                queue.append((x, y))

    while queue:
        x, y = queue.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny, nx] and match[ny, nx]:
                seen[ny, nx] = True
                queue.append((nx, ny))
    return seen


def _key_small_enclosed(rgb: Image.Image, target, tol: int, seen, min_area: int):
    """把「被包住、面积很小」的同色块也抠掉（字缝、字母里的白芯小洞）。

    logo 内部的大块白（比如圆形徽标的白底）会保留，避免把设计元素抠穿。
    """
    import numpy as np
    from collections import deque

    arr = np.asarray(rgb, dtype=np.int16)
    h, w, _ = arr.shape
    match = np.abs(arr - np.asarray(target, dtype=np.int16)).max(axis=2) <= tol
    todo = match & ~seen
    if not todo.any():
        return seen

    visited = np.zeros((h, w), dtype=bool)
    ys, xs = np.nonzero(todo)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if visited[y0, x0]:
            continue
        blob = [(x0, y0)]
        visited[y0, x0] = True
        queue = deque([(x0, y0)])
        while queue:
            x, y = queue.popleft()
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= nx < w and 0 <= ny < h and todo[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    blob.append((nx, ny))
                    queue.append((nx, ny))
        if len(blob) < min_area:
            for x, y in blob:
                seen[y, x] = True
    return seen


def key_background(img: Image.Image, mode: str = KEY_OFF, tol: int = 12) -> tuple[Image.Image, str]:
    """把「连到边缘的背景色」抠成透明（不碰内部同色像素）。

    为的是绕开 ComfyUI「加载图像」的坑：它把图 `convert("RGB")`，alpha 全丢，
    透明处只剩底下的 RGB（通常是白色），于是 PNG logo 贴上去自带一块白板。

    处理方式是从边框起做连通填充：只有和边缘连通、且颜色在容差内的区域才透明，
    logo 内部的白色（比如字缝、圆形里的白芯）不会被戳穿。返回 (结果, 说明)。
    """
    if mode == KEY_OFF or mode not in KEY_MODES:
        return img, ""

    src = img.convert("RGBA")
    w, h = src.size
    if w * h > _MAX_KEY_PX:
        return img, f"素材 {w}x{h} 太大，跳过去背景（建议直接接「透明蒙版」）"

    rgb = src.convert("RGB")
    corners = _corner_pixels(rgb)
    tol = max(0, min(80, int(tol)))

    if mode == KEY_WHITE:
        target = (255, 255, 255)
        label = "白底"
    elif mode == KEY_BLACK:
        target = (0, 0, 0)
        label = "黑底"
    else:
        # 自动：只有四角彼此接近才认为「有纯色底」，避免把照片背景吃掉
        if max(_diff(corners[0], c) for c in corners[1:]) > tol * 2 + 6:
            return img, "四角颜色不一致，判断不出纯色底，已跳过（可改用蒙版或指定纯白/纯黑）"
        # 取四角里出现最多的那个颜色当底色
        target = corners[0]
        label = "边角底色"

    if mode in (KEY_WHITE, KEY_BLACK) and not any(_diff(c, target) <= tol for c in corners):
        return img, f"四角都不接近{label}，没抠"

    import numpy as np

    if mode == KEY_AUTO:
        # 自动：只抠「连到边缘」的底色，logo 内部大块同色（白芯）原样保留；
        # 被包住的小块同色（字缝、字母里的小洞）也算背景，一并抠掉
        seen = _border_connected(rgb, target, tol)
        seen = _key_small_enclosed(rgb, target, tol, seen, max(48, int(0.0015 * w * h)))
        why = f"已抠掉{label}（边框连通 + 小洞，容差 {tol}）"
    else:
        # 用户明确说了「白底 / 黑底」：全局抠，内部同色也一起去掉
        arr = np.asarray(rgb, dtype=np.int16)
        seen = np.abs(arr - np.asarray(target, dtype=np.int16)).max(axis=2) <= tol
        why = f"已抠掉{label}（全局，容差 {tol}；logo 里的白芯也会被一起去掉）"

    if not seen.any():
        return img, f"边缘没有找到{label}，没抠"

    alpha = np.asarray(src.getchannel("A")).copy()
    alpha[seen] = 0
    out = src.copy()
    out.putalpha(Image.fromarray(alpha, mode="L"))
    return out, why


# ---------------------------------------------------------------- 框与素材的配对


def parse_slots(spec: str, boxes: list[dict], mat_count: int) -> tuple[list[int], list[str]]:
    """`box_slots` → 每张素材要贴进第几个框（1 起）。

    留空时只挑 obj 框（text 框留给后期叠字），按顺序取前 N 个。
    """
    notes: list[str] = []
    box_count = len(boxes)

    if not (spec or "").strip():
        obj_slots = [b["index"] for b in boxes if b["type"] != "text"]
        if not obj_slots:
            return [], ["版式里只有文字框，没有可贴的 obj 框"]
        if mat_count > len(obj_slots):
            notes.append(f"obj 框只有 {len(obj_slots)} 个，多出的 {mat_count - len(obj_slots)} 张素材没贴")
        return obj_slots[:mat_count], notes

    wanted: list[int] = []
    for chunk in str(spec).replace("，", ",").replace(" ", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            n = int(chunk)
        except ValueError:
            notes.append(f"「{chunk}」不是整数，已跳过")
            continue
        if not (1 <= n <= box_count):
            notes.append(f"框号 {n} 超出范围（共 {box_count} 个框），已跳过")
            continue
        wanted.append(n)

    if len(wanted) < mat_count:
        notes.append(f"只指定了 {len(wanted)} 个框，多出的 {mat_count - len(wanted)} 张素材没用上")
    return wanted, notes


# ---------------------------------------------------------------- 贴图
def _round_mask(size: tuple[int, int], radius: int) -> Image.Image:
    w, h = size
    r = max(0, min(int(radius), min(w, h) // 2))
    mask = Image.new("L", (w, h), 0)
    if r <= 0:
        mask.paste(255, (0, 0, w, h))
        return mask
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=r, fill=255)
    return mask


def resize_rgba(img: Image.Image, size: tuple[int, int], resample=Image.LANCZOS) -> Image.Image:
    """按「预乘 alpha」缩放 RGBA。

    普通 resize 会把透明处的 RGB（多半是白色）混进边缘像素，抠完图缩放出片时
    产品四周就多出一圈白边——这正是「透明底抠干净了还留一圈」的根因。
    先乘 alpha 再缩放、缩完除回去，边缘就不会带白。
    """
    import numpy as np

    src = img.convert("RGBA")
    if src.size == size:
        return src
    arr = np.asarray(src, dtype=np.float32)
    a = arr[..., 3:4] / 255.0
    pm = np.concatenate([arr[..., :3] * a, arr[..., 3:4]], axis=2)
    small = Image.fromarray(np.clip(pm + 0.5, 0, 255).astype("uint8"), mode="RGBA").resize(size, resample)
    b = np.asarray(small, dtype=np.float32)
    aa = b[..., 3:4] / 255.0
    rgb = np.where(aa > 0.004, b[..., :3] / np.maximum(aa, 1e-4), b[..., :3])
    return Image.fromarray(np.clip(np.concatenate([rgb, b[..., 3:4]], axis=2), 0, 255).astype("uint8"), mode="RGBA")


def place(material: Image.Image, box_w: int, box_h: int, fit: str, align: str, radius: int) -> Image.Image:
    """把素材摆进 box_w×box_h 的透明画板里，返回该画板。"""
    box_w = max(1, int(box_w))
    box_h = max(1, int(box_h))
    img = material.convert("RGBA")
    iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))

    ax, ay = _ANCHORS.get(align, (0.5, 0.5))
    scale = max(box_w / iw, box_h / ih) if fit == FIT_COVER else min(box_w / iw, box_h / ih)
    nw = max(1, int(round(iw * scale)))
    nh = max(1, int(round(ih * scale)))
    if (nw, nh) != (iw, ih):
        img = resize_rgba(img, (nw, nh), Image.LANCZOS)

    if fit == FIT_COVER:
        left = int(round((nw - box_w) * ax))
        top = int(round((nh - box_h) * ay))
        left = max(0, min(nw - box_w, left))
        top = max(0, min(nh - box_h, top))
        tile = img.crop((left, top, left + box_w, top + box_h))
    else:
        tile = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
        px = int(round((box_w - nw) * ax))
        py = int(round((box_h - nh) * ay))
        tile.alpha_composite(img, (max(0, px), max(0, py)))

    if int(radius) > 0:
        tile.putalpha(ImageChops.multiply(tile.getchannel("A"), _round_mask((box_w, box_h), int(radius))))
    return tile


def _text_layer_name(index: int, line: str) -> str:
    """图层名：`文案 1 · 前八个字`，翻 PSD 时一眼认得出是哪条。"""
    snippet = str(line or "").strip()
    if len(snippet) > 8:
        snippet = snippet[:8].rstrip(" ·、，。,.·-—") + "…"
    return f"文案 {index + 1} · {snippet}" if snippet else f"文案 {index + 1}"


def composite(
    base: Image.Image,
    layout_raw,
    materials: Iterable[Image.Image],
    fit: str = FIT_COVER,
    align: str = ALIGN_CENTER,
    padding: int = 0,
    radius: int = 0,
    slot_spec: str = "",
    alphas=None,
    key_mode: str = KEY_OFF,
    key_tol: int = 12,
    layers: list | None = None,
    copy_text: str = "",
    font_path: str = "",
    font_size: int = 0,
    line_gap: float = 1.2,
    text_color: str = "#FFFFFF",
    text_align: str = ALIGN_CENTER,
    auto_shrink: bool = True,
    size_ratio: int = 100,
    font_file: str = "",
) -> tuple[Image.Image, str]:
    """底图 + 版式坐标 + 素材图 + 文案 → 合成图（RGBA）与说明文字。

    `alphas` 与素材一一对应，每项可为 PIL "L" 图（外部 alpha，比如加载图像节点的 MASK）；
    `key_mode` 会在贴图前把连到边缘的底色抠成透明。
    `layers` 传一个空列表进来时，会把每张贴上去的素材按「画布坐标」记进去
    （v1.10.0 的分层导出靠它，不改动原有返回值）。
    `copy_text`（v1.11.0）一行一条文案，依次排进版式里的 `type=text` 框，同样记进 `layers`；
    行首写 `[字号=48 色=#C43E30 字体=黑体 对齐=右]` 可以只改这一条（v1.12.0）。
    """
    mats = [m for m in materials if m is not None]
    copies = text_layer.split_copies(copy_text)
    canvas = base.convert("RGBA").copy()
    if not mats and not copies:
        return canvas, f"没有接入素材图，原样返回（底图 {canvas.width}x{canvas.height}）"

    alpha_list = list(alphas) if alphas else []

    lw, lh, boxes = load_layout(layout_raw)
    if not boxes:
        raise ValueError("版式里一个框都没有：先在「CaiZidong视觉工场 版式框」里画框，再把「坐标JSON」接过来")

    bw, bh = canvas.size
    sx, sy = bw / max(1, lw), bh / max(1, lh)
    slots, notes = parse_slots(slot_spec, boxes, len(mats))

    done: list[str] = []
    for n, material in enumerate(mats):
        if n >= len(slots):
            break
        box = boxes[slots[n] - 1]

        # 透明通道：先补外部 alpha，再抠底色（两者可叠加，蒙版更精确时优先蒙版）
        src = material
        if n < len(alpha_list) and alpha_list[n] is not None:
            src = apply_alpha(src, alpha_list[n])
        if key_mode != KEY_OFF:
            keyed, why = key_background(src, key_mode, key_tol)
            if why:
                notes.append(f"素材{n + 1} {why}")
            src = keyed

        x1, y1, x2, y2 = box["bbox"]
        x1, x2 = int(round(x1 * sx)), int(round(x2 * sx))
        y1, y2 = int(round(y1 * sy)), int(round(y2 * sy))
        pad = max(0, int(padding))
        x1, y1, x2, y2 = x1 + pad, y1 + pad, x2 - pad, y2 - pad
        if x2 - x1 < 2 or y2 - y1 < 2:
            notes.append(f"框{slots[n]} 扣掉内边距后太小，已跳过")
            continue
        tile = place(src, x2 - x1, y2 - y1, fit, align, radius)
        canvas.alpha_composite(tile, (x1, y1))
        if layers is not None:
            layers.append({
                "name": f"素材 {n + 1}",
                "image": tile,
                "x": x1,
                "y": y1,
                "box": slots[n],
                "kind": "image",
            })
        done.append(f"框{slots[n]}←{material.width}x{material.height}")

    # ---- v1.11.0 文案：第 N 条进第 N 个文字框，压在素材之上
    # v1.12.0：行首标记可以只改这一条的字号 / 色 / 字体 / 对齐 / 行距
    text_done: list[str] = []
    text_boxes = [b for b in boxes if str(b.get("type", "")).lower() == "text"]
    if copies:
        if not text_boxes:
            notes.append(f"有 {len(copies)} 条文案，但版式里没有文字框：先在版式框里画 type=text 的框")
        else:
            if len(copies) > len(text_boxes):
                notes.append(f"文字框只有 {len(text_boxes)} 个，多出的 {len(copies) - len(text_boxes)} 条文案没排")
            color = text_layer.parse_color(text_color)
            font_cache: dict[str, str] = {"": font_path}

            def _font_for(name: str) -> str:
                key = (name or "").strip()
                if key in font_cache:
                    return font_cache[key]
                path = text_layer.resolve_font(key, font_file)
                font_cache[key] = path
                return path

            for n, raw_line in enumerate(copies[: len(text_boxes)]):
                box = text_boxes[n]
                line, opts = text_layer.parse_line(raw_line)
                if not line:
                    notes.append(f"第{n + 1}条文案只有标记、没有文字，已跳过")
                    continue
                x1, y1, x2, y2 = box["bbox"]
                x1, x2 = int(round(x1 * sx)), int(round(x2 * sx))
                y1, y2 = int(round(y1 * sy)), int(round(y2 * sy))
                pad = max(0, int(padding))
                x1, y1, x2, y2 = x1 + pad, y1 + pad, x2 - pad, y2 - pad
                if x2 - x1 < 2 or y2 - y1 < 2:
                    notes.append(f"文字框{box['index']} 扣掉内边距后太小，这条文案没排")
                    continue
                line_color = text_layer.parse_color(opts["color"], color) if "color" in opts else color
                line_align = opts.get("align") or text_align
                line_gap_use = float(opts.get("gap") or line_gap)
                line_size = int(opts.get("size") if "size" in opts else font_size)
                try:
                    tile, meta = text_layer.render_text(
                        line,
                        x2 - x1,
                        y2 - y1,
                        _font_for(opts.get("font", "")),
                        font_size=line_size,
                        line_gap=line_gap_use,
                        color=line_color,
                        align=line_align,
                        auto_shrink=bool(auto_shrink),
                        size_ratio=int(size_ratio),
                    )
                except ValueError as exc:
                    notes.append(f"第{n + 1}条文案没排：{exc}")
                    continue
                canvas.alpha_composite(tile, (x1, y1))
                if layers is not None:
                    layers.append({
                        "name": _text_layer_name(n, line),
                        "image": tile,
                        "x": x1,
                        "y": y1,
                        "box": box["index"],
                        "kind": "text",
                    })
                text_done.append(f"框{box['index']}←{meta['size']}px/{meta['lines']}行")

    skipped = len(boxes) - len(done)
    head = f"底图 {bw}x{bh}"
    if (bw, bh) != (lw, lh):
        head += f" / 版式画布 {lw}x{lh}（坐标已按比例折算）"
    info = f"{head}；贴了 {len(done)} 张（{'、'.join(done)}）；{skipped} 个框未贴（文字 / 占位框正常）"
    if text_done:
        info += f"；文案 {len(text_done)} 条已排入文字框（{'、'.join(text_done)}）"
    if notes:
        info += "；" + "；".join(notes)
    return canvas, info