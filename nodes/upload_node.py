"""节点 12：CaiZidong视觉工场 上传 —— 把图 / 视频 / 音频传到腾讯云 COS，输出公网 URL。

给「方舟 / 即梦系只收公网 URL」这类要求用：本地素材在 ComfyUI 里只有一个
127.0.0.1 的地址，外部服务器拉不到；这个节点直接把文件 PUT 到自己的桶里，
吐出可以直接填进 `video_urls` / `audio_urls` 的链接。
"""

from __future__ import annotations

import io
import os
import time

from ..draftbench.cos import CosError, describe_config, content_type_for, object_url, put_object, resolve_config
from ..draftbench.media import audio_to_wav_bytes, unique_name, video_to_bytes


def _frames(tensor) -> list:
    """IMAGE[batch] → [PIL]，保留 4 通道（透明图上传后还是透明的）。"""
    import numpy as np
    from PIL import Image

    if tensor is None:
        return []
    arr = tensor.detach().cpu().numpy() if hasattr(tensor, "detach") else np.asarray(tensor)
    if arr.ndim == 3:
        arr = arr[None, ...]
    out = []
    for frame in arr:
        data = np.clip(frame * 255.0 + 0.5, 0, 255).astype("uint8")
        mode = "RGBA" if data.shape[-1] == 4 else "RGB"
        out.append(Image.fromarray(data, mode=mode))
    return out


def _png_bytes(image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _join_key(folder: str, name: str) -> str:
    folder = (folder or "").strip().strip("/")
    name = (name or "").strip().lstrip("/")
    return f"{folder}/{name}" if folder else name


def _split_name(name: str) -> tuple[str, str]:
    stem, ext = os.path.splitext(os.path.basename(name))
    return stem, ext


class DraftbenchUploadNode:
    """把接进来的媒体传到 COS，输出公网 URL。

    一次可以同时传图 / 视频 / 音频；输出 `url` 是换行分隔的地址列表，
    `report` 是每条素材的上传结果。密钥优先用节点上填的，其次是
    `~/.draftbench/cos.json`，最后是环境变量。
    """

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "upload"
    NO_ADVANCED = True
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("公网地址", "上传说明")
    DESCRIPTION = (
        "把图 / 视频 / 音频上传到腾讯云 COS，输出公网 URL（可直接填进视频节点的 video_urls）。"
        "密钥优先级：节点控件 > ~/.draftbench/cos.json > 环境变量。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "folder": ("STRING", {
                    "default": "draftbench",
                    "multiline": False,
                    "tooltip": "上传到桶里的哪个目录，如 draftbench；留空就是根目录",
                }),
                "file_name": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "文件名（可省扩展名）。留空自动按时间命名；接多张图会自动加 _1、_2 序号",
                }),
            },
            "optional": {
                "image": ("IMAGE", {"tooltip": "要上传的图，接多个会依次长出 图像 2、图像 3…；batch 里每张都会单独上传"}),
                "video": ("VIDEO", {"tooltip": "要上传的视频，接「加载视频」或「CaiZidong视觉工场 视频生成」的输出"}),
                "audio": ("AUDIO", {"tooltip": "要上传的音频，会转成 wav 再传"}),
                "video_path": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "VIDEO 接口没接时用：本地视频文件路径，直接读文件上传",
                }),
                "secret_id": ("STRING", {"default": "", "multiline": False, "tooltip": "留空则读 ~/.draftbench/cos.json"}),
                "secret_key": ("STRING", {"default": "", "multiline": False, "tooltip": "留空则读 ~/.draftbench/cos.json"}),
                "bucket": ("STRING", {"default": "", "multiline": False, "tooltip": "如 comfy-videos01-1558196924；留空读配置文件"}),
                "region": ("STRING", {"default": "", "multiline": False, "tooltip": "如 ap-beijing；留空读配置文件"}),
            },
        }

    def upload(
        self,
        folder="draftbench",
        file_name="",
        image=None,
        video=None,
        audio=None,
        video_path="",
        secret_id="",
        secret_key="",
        bucket="",
        region="",
        **kwargs,
    ):
        config = resolve_config(secret_id, secret_key, bucket, region)
        stem, ext = _split_name(file_name or "")
        stamp = time.strftime("%Y%m%d-%H%M%S")

        assets: list[tuple[str, bytes, str, str]] = []  # (kind, data, key, content_type)

        frames = _frames(image)
        for index, frame in enumerate(frames, start=1):
            if stem:
                name = f"{stem}{ext or '.png'}" if len(frames) == 1 else f"{stem}_{index}{ext or '.png'}"
            else:
                name = unique_name("image", ".png")
            assets.append(("图像", _png_bytes(frame), _join_key(folder, name), "image/png"))

        video_bytes = video_to_bytes(video) if video is not None else None
        if video_bytes is None and (video_path or "").strip():
            path = video_path.strip()
            if os.path.isfile(path):
                with open(path, "rb") as handle:
                    video_bytes = handle.read()
                if not stem:
                    stem = os.path.splitext(os.path.basename(path))[0]
                    ext = os.path.splitext(path)[1]
        if video_bytes:
            name = f"{stem}{ext or '.mp4'}" if stem else unique_name("video", ".mp4")
            assets.append(("视频", video_bytes, _join_key(folder, name), content_type_for(name, "video/mp4")))

        audio_bytes = audio_to_wav_bytes(audio) if audio is not None else None
        if audio_bytes:
            name = f"{stem}{ext or '.wav'}" if stem else unique_name("audio", ".wav")
            assets.append(("音频", audio_bytes, _join_key(folder, name), "audio/wav"))

        if not assets:
            raise ValueError(
                "CaiZidong视觉工场 上传：没有可上传的素材。接 image / video / audio，或在 video_path 里写本地文件路径"
            )

        urls: list[str] = []
        lines: list[str] = [f"桶：{describe_config(config)}"]
        for kind, data, key, ctype in assets:
            try:
                url = put_object(
                    data,
                    key,
                    config["bucket"],
                    config["region"],
                    config["secret_id"],
                    config["secret_key"],
                    ctype,
                )
            except CosError as exc:
                raise ValueError(str(exc)) from exc
            urls.append(url)
            lines.append(f"{kind} {key} → {url}（{len(data) / 1024 / 1024:.2f} MB）")

        if len(urls) == 1:
            lines.append("把这行填进视频节点的 video_urls（一行一个 URL）")
        else:
            lines.append("把下面这些填进 video_urls / audio_urls，一行一个，顺序就是 @视频N / @音频N")
        return ("\n".join(urls), "\n".join(lines))


NODE_CLASS_MAPPINGS = {"DraftbenchUpload": DraftbenchUploadNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchUpload": "CaiZidong视觉工场 上传·媒体转地址"}