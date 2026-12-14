"""把带透明通道的图导出成 PSD / AI，不依赖任何第三方库。

- PSD：按 Adobe 规范手写 8-bit RGB + Alpha、未压缩（compression=0）。
  单图层版是兜底；v1.10.0 起支持多图层（底图 / 每个素材各一层，带偏移矩形），
  图层名用 `luni` 标签存 UTF-16，所以中文图层名在 Photoshop 里不会变成问号。
- AI：Illustrator 9 之后的 .ai 本质就是「PDF 兼容」文件，这里写一个内嵌
  位图 XObject 的 PDF（RGB + SMask 承载透明）。多图层用 PDF 的 OCG（可选内容组）
  表达，Illustrator 打开时能按「PDF 图层」分成多个图层。
"""

from __future__ import annotations

import struct
import zlib
from typing import Tuple

import numpy as np
from PIL import Image


def _planes(image: Image.Image) -> Tuple[int, int, bytes, bytes, bytes, bytes]:
    """RGBA 图 → (宽, 高, R, G, B, A) 四段原始字节。"""
    img = image.convert("RGBA")
    width, height = img.size
    arr = np.asarray(img, dtype=np.uint8)
    return (
        width,
        height,
        np.ascontiguousarray(arr[..., 0]).tobytes(),
        np.ascontiguousarray(arr[..., 1]).tobytes(),
        np.ascontiguousarray(arr[..., 2]).tobytes(),
        np.ascontiguousarray(arr[..., 3]).tobytes(),
    )


# ---------------------------------------------------------------- PSD


def _pascal_name(name: str) -> bytes:
    raw = name.encode("ascii", "replace")
    out = bytes([len(raw)]) + raw
    while len(out) % 4:
        out += b"\0"
    return out


def write_psd(path: str, image: Image.Image, layer_name: str = "CaiZidong视觉工场") -> str:
    """写一个单图层、RGB+Alpha、未压缩的 PSD。"""
    width, height, red, green, blue, alpha = _planes(image)

    header = (
        b"8BPS"
        + struct.pack(">H", 1)  # version 1 = PSD
        + b"\0" * 6
        + struct.pack(">H", 4)  # 4 个通道：A, R, G, B
        + struct.pack(">II", height, width)
        + struct.pack(">H", 8)  # 8 bit
        + struct.pack(">H", 3)  # RGB
    )
    color_mode = struct.pack(">I", 0)
    image_resources = struct.pack(">I", 0)

    # ---- 图层记录（通道顺序 -1=A, 0=R, 1=G, 2=B） ----
    planes = [alpha, red, green, blue]
    channel_ids = [-1, 0, 1, 2]
    per_channel_len = width * height + 2  # 原始数据 + 2 字节压缩标记

    record = struct.pack(">iiii", 0, 0, height, width) + struct.pack(">H", 4)
    for channel_id in channel_ids:
        record += struct.pack(">hI", channel_id, per_channel_len)
    record += b"8BIM" + b"norm" + bytes([255, 0, 0, 0])  # 混合模式 norm / 不透明度 255

    extra = struct.pack(">I", 0) + struct.pack(">I", 0) + _pascal_name(layer_name)
    record += struct.pack(">I", len(extra)) + extra

    channel_data = b"".join(struct.pack(">H", 0) + plane for plane in planes)
    layer_info = struct.pack(">h", 1) + record + channel_data
    if len(layer_info) % 2:
        layer_info += b"\0"

    section = struct.pack(">I", len(layer_info)) + layer_info + struct.pack(">I", 0)
    layer_and_mask = struct.pack(">I", len(section)) + section

    # ---- 合并图像数据（兼容性要求） ----
    merged = struct.pack(">H", 0) + red + green + blue + alpha

    with open(path, "wb") as fh:
        fh.write(header + color_mode + image_resources + layer_and_mask + merged)
    return path


def _luni_block(name: str) -> bytes:
    """图层名的 Unicode 版本（`8BIM`+`luni`）。没有它，Photoshop 只认 Pascal 名的 ASCII，中文变问号。"""
    text = name.encode("utf-16-be")
    body = struct.pack(">I", len(name)) + text
    if len(body) % 2:
        body += b"\0"
    return b"8BIM" + b"luni" + struct.pack(">I", len(body)) + body


def _clip_layer(layer: dict, canvas_w: int, canvas_h: int):
    """把图层裁到画布内，返回 {name, image, rect=(top,left,bottom,right)}；完全在画布外返回 None。"""
    img = layer["image"].convert("RGBA")
    x, y = int(layer.get("x", 0)), int(layer.get("y", 0))
    left, top = max(0, x), max(0, y)
    right, bottom = min(canvas_w, x + img.width), min(canvas_h, y + img.height)
    if right <= left or bottom <= top:
        return None
    if (left, top, right, bottom) != (x, y, x + img.width, y + img.height):
        img = img.crop((left - x, top - y, right - x, bottom - y))
    return {"name": str(layer.get("name") or "图层"), "image": img, "rect": (top, left, bottom, right)}


def _layer_planes(img: Image.Image):
    arr = np.asarray(img.convert("RGBA"), dtype=np.uint8)
    return [
        np.ascontiguousarray(arr[..., 3]).tobytes(),  # A → -1
        np.ascontiguousarray(arr[..., 0]).tobytes(),  # R → 0
        np.ascontiguousarray(arr[..., 1]).tobytes(),  # G → 1
        np.ascontiguousarray(arr[..., 2]).tobytes(),  # B → 2
    ]


def write_psd_layered(path: str, canvas: Image.Image, layers: list[dict]) -> str:
    """写多图层 PSD：`layers` 按「从下到上」给，每项 {name, image, x, y}。

    PSD 里图层记录是「从底层开始往上」排的（第一条 = 最底层），跟我们传入的顺序一致；
    每层只占自己的矩形（不铺满画布），文件不会因为图层多而膨胀到几百 MB。
    """
    width, height = canvas.size
    prepared = [e for e in (_clip_layer(l, width, height) for l in layers) if e is not None]
    if not prepared:
        prepared = [{"name": "图层 1", "image": canvas.convert("RGBA"), "rect": (0, 0, height, width)}]

    records: list[bytes] = []
    datas: list[bytes] = []
    for entry in prepared:  # 底层 → 顶层，和 PSD 记录顺序一致
        top, left, bottom, right = entry["rect"]
        planes = _layer_planes(entry["image"])
        record = struct.pack(">iiii", top, left, bottom, right) + struct.pack(">H", 4)
        for channel_id, plane in zip((-1, 0, 1, 2), planes):
            record += struct.pack(">hI", channel_id, len(plane) + 2)
        record += b"8BIM" + b"norm" + bytes([255, 0, 0, 0])  # 混合模式 norm / 不透明度 255
        extra = struct.pack(">I", 0) + struct.pack(">I", 0)  # 图层蒙版 / 混合区间：空
        extra += _pascal_name(entry["name"]) + _luni_block(entry["name"])
        if len(extra) % 2:
            extra += b"\0"
        record += struct.pack(">I", len(extra)) + extra
        records.append(record)
        datas.append(b"".join(struct.pack(">H", 0) + plane for plane in planes))

    layer_info = struct.pack(">h", len(prepared)) + b"".join(records) + b"".join(datas)
    if len(layer_info) % 2:
        layer_info += b"\0"
    section = struct.pack(">I", len(layer_info)) + layer_info + struct.pack(">I", 0)
    layer_and_mask = struct.pack(">I", len(section)) + section

    width, height, red, green, blue, alpha = _planes(canvas)
    header = (
        b"8BPS"
        + struct.pack(">H", 1)
        + b"\0" * 6
        + struct.pack(">H", 4)
        + struct.pack(">II", height, width)
        + struct.pack(">H", 8)
        + struct.pack(">H", 3)
    )
    merged = struct.pack(">H", 0) + red + green + blue + alpha

    with open(path, "wb") as fh:
        fh.write(header + struct.pack(">I", 0) + struct.pack(">I", 0) + layer_and_mask + merged)
    return path


# ---------------------------------------------------------------- AI（PDF 兼容）


def write_ai(path: str, image: Image.Image) -> str:
    """写 PDF 兼容的 .ai：页面尺寸按 72dpi 取像素值，位图 + SMask 保留透明。"""
    width, height, red, green, blue, alpha = _planes(image)

    rgb_raw = bytearray(width * height * 3)
    rgb_raw[0::3] = red
    rgb_raw[1::3] = green
    rgb_raw[2::3] = blue
    rgb_data = zlib.compress(bytes(rgb_raw), 6)
    alpha_data = zlib.compress(alpha, 6)

    content = f"q\n{width} 0 0 {height} 0 0 cm\n/Im0 Do\nQ\n".encode("ascii")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
            f"/Resources << /XObject << /Im0 5 0 R >> /ProcSet [/PDF /ImageC] >> "
            f"/Contents 4 0 R >>"
        ).encode("ascii"),
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream",
        (
            f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
            f"/SMask 6 0 R /Length {len(rgb_data)} >>\nstream\n"
        ).encode("ascii")
        + rgb_data
        + b"\nendstream",
        (
            f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
            f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode "
            f"/Length {len(alpha_data)} >>\nstream\n"
        ).encode("ascii")
        + alpha_data
        + b"\nendstream",
        b"<< /Producer (ComfyUI Draftbench) /Creator (ComfyUI Draftbench) >>",
    ]

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode("ascii") + body + b"\nendobj\n"

    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode("ascii")
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode("ascii")
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 7 0 R >>\n"
        f"startxref\n{xref_at}\n%%EOF\n"
    ).encode("ascii")

    with open(path, "wb") as fh:
        fh.write(bytes(out))
    return path


def _flate_rgb(img: Image.Image) -> tuple[bytes, bytes, int, int]:
    """RGBA 图 → (压缩后的 RGB 数据, 压缩后的 alpha, 宽, 高)。"""
    rgba = np.asarray(img.convert("RGBA"), dtype=np.uint8)
    h, w = rgba.shape[:2]
    rgb = np.ascontiguousarray(rgba[..., :3]).tobytes()
    alpha = np.ascontiguousarray(rgba[..., 3]).tobytes()
    return zlib.compress(rgb, 6), zlib.compress(alpha, 6), w, h


def _pdf_name(text: str) -> str:
    """PDF 里的中文名称要用 UTF-16BE 十六进制串。"""
    return "<FEFF" + text.encode("utf-16-be").hex().upper() + ">"


def write_ai_layered(path: str, canvas: Image.Image, layers: list[dict]) -> str:
    """写多图层 AI（PDF 兼容 + OCG 可选内容组）：`layers` 从下到上，每项 {name, image, x, y}。

    Illustrator 打开这种文件时，OCG 会变成「图层」，每层是一个独立的位图对象，
    可以单独隐藏 / 移动 / 调不透明度。
    """
    width, height = canvas.size
    prepared = [e for e in (_clip_layer(l, width, height) for l in layers) if e is not None]
    if not prepared:
        prepared = [{"name": "图层 1", "image": canvas.convert("RGBA"), "rect": (0, 0, height, width)}]

    count = len(prepared)
    image_ids = [5 + 2 * i for i in range(count)]
    smask_ids = [6 + 2 * i for i in range(count)]
    ocg_ids = [5 + 2 * count + i for i in range(count)]
    info_id = 5 + 3 * count

    content = bytearray()
    for index, entry in enumerate(prepared):
        top, left, bottom, right = entry["rect"]
        w, h = right - left, bottom - top
        content += (
            f"/OC /L{index} BDC\nq\n1 0 0 1 {left} {height - bottom} cm\n"
            f"{w} 0 0 {h} 0 0 cm\n/Im{index} Do\nQ\nEMC\n"
        ).encode("ascii")

    xobjects = " ".join(f"/Im{i} {image_ids[i]} 0 R" for i in range(count))
    properties = " ".join(f"/L{i} {ocg_ids[i]} 0 R" for i in range(count))

    bodies: dict[int, bytes] = {
        1: (
            f"<< /Type /Catalog /Pages 2 0 R /OCProperties << /OCGs [{' '.join(f'{i} 0 R' for i in ocg_ids)}] "
            f"/D << /Name (Layers) /Order [{' '.join(f'{i} 0 R' for i in ocg_ids)}] "
            f"/ON [{' '.join(f'{i} 0 R' for i in ocg_ids)}] /OFF [] >> >> >>"
        ).encode("ascii"),
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
            f"/Resources << /XObject << {xobjects} >> /Properties << {properties} >> "
            f"/ProcSet [/PDF /ImageC] >> /Contents 4 0 R >>"
        ).encode("ascii"),
        4: b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + bytes(content) + b"endstream",
    }

    for index, entry in enumerate(prepared):
        rgb_data, alpha_data, iw, ih = _flate_rgb(entry["image"])
        bodies[image_ids[index]] = (
            f"<< /Type /XObject /Subtype /Image /Width {iw} /Height {ih} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
            f"/SMask {smask_ids[index]} 0 R /Length {len(rgb_data)} >>\nstream\n"
        ).encode("ascii") + rgb_data + b"\nendstream"
        bodies[smask_ids[index]] = (
            f"<< /Type /XObject /Subtype /Image /Width {iw} /Height {ih} "
            f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode "
            f"/Length {len(alpha_data)} >>\nstream\n"
        ).encode("ascii") + alpha_data + b"\nendstream"
        bodies[ocg_ids[index]] = f"<< /Type /OCG /Name {_pdf_name(entry['name'])} >>".encode("ascii")

    bodies[info_id] = b"<< /Producer (ComfyUI Draftbench) /Creator (ComfyUI Draftbench) >>"

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for index in range(1, info_id + 1):
        offsets[index] = len(out)
        out += f"{index} 0 obj\n".encode("ascii") + bodies[index] + b"\nendobj\n"

    xref_at = len(out)
    out += f"xref\n0 {info_id + 1}\n".encode("ascii")
    out += b"0000000000 65535 f \n"
    for index in range(1, info_id + 1):
        out += f"{offsets[index]:010d} 00000 n \n".encode("ascii")
    out += (
        f"trailer\n<< /Size {info_id + 1} /Root 1 0 R /Info {info_id} 0 R >>\n"
        f"startxref\n{xref_at}\n%%EOF\n"
    ).encode("ascii")

    with open(path, "wb") as fh:
        fh.write(bytes(out))
    return path