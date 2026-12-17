"""CaiZidong视觉工场 画幅：一个宽高比 + 图像 / 视频各自的分辨率，统一喂给图像与视频节点。

图像的分辨率是连续倍率（1.0 = 1024px 基准，按面积等比），视频是离散档位（480p / 720p / 1080p / 2k / 4k，
按短边换算）——两套口径没法合成一个参数，所以宽高比共用，分辨率分成两项。
"""

from ..draftbench.http_api import log
from ..draftbench.sizing import ASPECT_RATIOS, resolve_size, resolve_video_size

# 图像分辨率档位 → 倍率（与图像节点「分辨率」控件同一套口径）
IMAGE_RESOLUTIONS = {
    "1K": 1.0,
    "1.5K": 1.5,
    "2K": 2.0,
    "3K": 3.0,
    "4K": 4.0,
}

# 视频清晰度档位（与视频节点「分辨率」下拉保持一致）
VIDEO_RESOLUTIONS = ["480p", "720p", "1080p", "2k", "4k"]


class DraftbenchRatioNode:
    """宽高比 + 两套分辨率 → 一路喂图像、一路喂视频，比例不会各说各话。"""

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "build"
    NO_ADVANCED = True
    RETURN_TYPES = ("STRING", "FLOAT", "STRING", "STRING")
    RETURN_NAMES = ("宽高比", "图像分辨率", "视频清晰度", "尺寸预览")
    DESCRIPTION = (
        "统一画幅：选一个宽高比，图像和视频都跟着它走。"
        "图像用「图像分辨率」（1K = 1024px 基准，按面积等比），视频用「视频清晰度」（480p / 720p / 1080p / 2k / 4k，按短边换算）——"
        "两套口径不同，所以分开设。底下的「尺寸预览」会写出两边实际会出多大，方便核对。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "ratio": (
                    list(ASPECT_RATIOS),
                    {
                        "default": "1:1",
                        "tooltip": "共用宽高比：图像和视频都用这一个",
                    },
                ),
            },
            "optional": {
                "image_resolution": (
                    list(IMAGE_RESOLUTIONS),
                    {
                        "default": "1K",
                        "tooltip": "图像分辨率档位：1K = 1024px 基准，按面积等比；接给图像节点的「分辨率」",
                    },
                ),
                "video_resolution": (
                    list(VIDEO_RESOLUTIONS),
                    {
                        "default": "720p",
                        "tooltip": "视频清晰度档位：按短边换算；接给视频节点的「分辨率」",
                    },
                ),
            },
        }

    def build(self, ratio="1:1", image_resolution="1K", video_resolution="720p"):
        name = str(ratio).strip()
        image_scale = float(IMAGE_RESOLUTIONS.get(str(image_resolution).strip(), 1.0))
        video_tier = str(video_resolution).strip()
        if video_tier not in VIDEO_RESOLUTIONS:
            video_tier = "720p"

        if name not in ASPECT_RATIOS:
            raise ValueError(f"宽高比「{name}」认不出，可用：{' / '.join(ASPECT_RATIOS)}")

        image_px = resolve_size(name, image_scale)
        video_px = resolve_video_size(name, video_tier)

        text = f"宽高比 {name} · 图像 {image_px or '自动'} · 视频 {video_px or '自动'}"
        log(f"画幅：{text}")

        return {
            "ui": {"draftbench_status": [text]},
            "result": (name, image_scale, video_tier, text),
        }