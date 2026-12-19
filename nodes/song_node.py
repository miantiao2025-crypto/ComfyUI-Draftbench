"""节点 15：CaiZidong视觉工场 歌曲（RunningHub Suno 自定义歌曲 v5）。"""

from __future__ import annotations

import os

import torch

from ..draftbench.config import merge_json_override, pick_model, remember_model
from ..draftbench.http_api import download_bytes, log, new_session
from ..draftbench.media import (
    audio_bytes_to_audio,
    bytes_to_tensor,
    merge_audio_batch,
    save_bytes,
    save_preview_ui,
)
from ..draftbench.rh_client import is_rh, pick_urls, resolve_for, rh_path, run as rh_run


class DraftbenchSongNode:
    """写歌：给歌名、歌词、风格，一次出 2 首（含 2 张封面）。"""

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "compose"
    RETURN_TYPES = ("AUDIO", "IMAGE", "STRING")
    RETURN_NAMES = ("音频", "封面", "说明")
    DESCRIPTION = "按歌词 + 风格生成歌曲（RunningHub · Suno v5）：一单 2 首，音频接「预览音频」，封面接预览或导出。"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_config": ("API_CONFIG", {"tooltip": "接「CaiZidong视觉工场 RH 配置」，并在它上面选「音频｜Suno 自定义歌曲 v5」"}),
                "title": ("STRING", {"default": "", "multiline": False, "tooltip": "歌名，必填"}),
                "lyrics": ("STRING", {"default": "", "multiline": True,
                                     "tooltip": "歌词，必填；用 [Verse] / [Chorus] 这类标签分段效果更好"}),
                "tags": ("STRING", {"default": "", "multiline": False,
                                    "tooltip": "风格，必填，如 pop, acoustic, female vocal, 90 bpm"}),
            },
            "optional": {
                "model": ("STRING", {"default": "", "multiline": False,
                                     "tooltip": "留空 = 用 RH 配置里选的模型；填了以这里为准"}),
                "advanced": ("BOOLEAN", {
                    "default": False,
                    "label_on": "高级参数 开",
                    "label_off": "高级参数 关",
                    "tooltip": "打开后显示额外字段与保存路径",
                }),
                "extra_body": ("STRING", {"default": "{}", "multiline": True,
                                          "tooltip": "额外字段 JSON，会合并进请求体（同名覆盖）"}),
                "filename_prefix": ("STRING", {"default": "api_audio/song", "multiline": False,
                                               "tooltip": "音频保存到 output 下的相对路径"}),
                "cover_prefix": ("STRING", {"default": "api_audio/song_cover", "multiline": False,
                                            "tooltip": "封面图保存到 output 下的相对路径"}),
            },
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")

    def compose(
        self,
        api_config,
        title,
        lyrics,
        tags,
        model="",
        advanced=False,
        extra_body="{}",
        filename_prefix="api_audio/song",
        cover_prefix="api_audio/song_cover",
    ):
        name = (title or "").strip()
        words = (lyrics or "").strip()
        style = (tags or "").strip()
        missing = [label for label, value in (("title（歌名）", name), ("lyrics（歌词）", words), ("tags（风格）", style)) if not value]
        if missing:
            raise ValueError(
                "Suno 这三项都必填，现在缺：" + "、".join(missing)
                + "。纯音乐也要写歌名和风格，歌词里放 [Instrumental] 即可。"
            )

        if not is_rh(api_config):
            raise ValueError(
                "这个节点只对接 RunningHub：把「CaiZidong视觉工场 RH 配置」的「接口配置」接进来，"
                "并在它上面选「音频｜Suno 自定义歌曲 v5」。"
            )
        model_name = pick_model(api_config, "audio", model, "", log)
        # v2.26.0：一份 RH 配置可挂四类模型，先取「音频」那一套；生成节点的模型名优先
        cfg = resolve_for(api_config, "audio", model_name)
        path = rh_path(cfg)
        if not path:
            raise ValueError("接的配置不是任务式模型：请选「音频｜Suno 自定义歌曲 v5 · rh-suno-custom-v5」")

        session = new_session(cfg)
        body = {"title": name, "prompt": words, "tags": style}
        merge_json_override(body, extra_body)
        log(f"歌曲生成：{name} | 风格={style} | 歌词 {len(words)} 字")

        got = rh_run(session, cfg, path, body, poll_interval=5, max_wait=1800, expect="歌曲任务")
        audio_urls = pick_urls(got["results"], "audio")
        cover_urls = pick_urls(got["results"], "image")
        if not audio_urls:
            raise RuntimeError(f"Suno 任务 {got['taskId']} 成功了但没挑出音频：{got['results']}")
        log(f"拿到 {len(audio_urls)} 首音频、{len(cover_urls)} 张封面")

        audios = []
        saved_lines = []
        for index, url in enumerate(audio_urls, start=1):
            data = download_bytes(session, cfg, url, max_mb=256.0)
            audios.append(audio_bytes_to_audio(data))
            ext = os.path.splitext(url.split("?")[0])[1] or ".mp3"
            prefix = os.path.basename(filename_prefix or "song") + (f"_{index}" if len(audio_urls) > 1 else "")
            saved = save_bytes(data, prefix=prefix, subdir=os.path.dirname(filename_prefix or ""), ext=ext)
            seconds = float(audios[-1]["waveform"].shape[-1]) / max(1, int(audios[-1]["sample_rate"]))
            saved_lines.append(f"{saved}（{seconds:.0f}s）")
            log(f"第 {index} 首已保存：{saved}（{seconds:.1f}s）")

        covers = []
        for index, url in enumerate(cover_urls, start=1):
            data = download_bytes(session, cfg, url, max_mb=64.0)
            covers.append(bytes_to_tensor(data))
            ext = os.path.splitext(url.split("?")[0])[1] or ".jpg"
            save_bytes(data, prefix=os.path.basename(cover_prefix or "cover") + (f"_{index}" if len(cover_urls) > 1 else ""),
                       subdir=os.path.dirname(cover_prefix or ""), ext=ext)

        if covers:
            cover_out = torch.cat(covers, dim=0)
        else:
            # 没封面就给一张 1x1 黑图，线路不用断
            cover_out = torch.zeros((1, 8, 8, 3))
            log("这次没拿到封面图，封面输出为占位黑图")

        audio = merge_audio_batch(audios)
        remember_model("audio", model_name or "rh-suno-custom-v5")
        info = "\n".join(saved_lines + [url for url in audio_urls])
        ui = {"images": save_preview_ui(cover_out), "text": [info]}
        return {"ui": ui, "result": (audio, cover_out, info)}


NODE_CLASS_MAPPINGS = {"DraftbenchSong": DraftbenchSongNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchSong": "CaiZidong视觉工场 歌曲"}
