"""节点 14：CaiZidong视觉工场 语音（RunningHub Doubao 语音合成 2.0）。"""

from __future__ import annotations

import os

from ..draftbench.config import merge_json_override, pick_model, remember_model
from ..draftbench.http_api import download_bytes, log, new_session, request_bytes
from ..draftbench.media import audio_bytes_to_audio, save_bytes
from ..draftbench.rh_client import is_rh, pick_urls, resolve_for, rh_path, run as rh_run

DEFAULT_SPEAKER = "zh_male_shaonianzixin_uranus_bigtts"
AUDIO_FORMATS = ["mp3", "wav", "pcm", "ogg_opus"]


class DraftbenchSpeechNode:
    """文字转语音：接「RH 配置」选的 Doubao 语音合成 2.0，出来是能直接播的 AUDIO。"""

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "speak"
    RETURN_TYPES = ("AUDIO", "STRING")
    RETURN_NAMES = ("音频", "说明")
    DESCRIPTION = "把文字读成语音：接「RH 配置」走 Doubao 语音合成 2.0；接普通「配置」走 OpenAI 兼容的 /audio/speech。输出 ComfyUI 原生音频。"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_config": ("API_CONFIG", {"tooltip": "接「RH 配置」（Doubao 语音）或普通「配置」（OpenAI 兼容 /audio/speech）"}),
                "text": ("STRING", {"default": "", "multiline": True, "tooltip": "要朗读的文字"}),
                "model": ("STRING", {"default": "", "multiline": False,
                                     "tooltip": "留空 = 用配置节点里选的「音频模型」；这里填了就以这里为准"}),
            },
            "optional": {
                "speaker": ("STRING", {"default": DEFAULT_SPEAKER, "multiline": False,
                                       "tooltip": "RH 走 Doubao 音色 id（以 _bigtts 结尾）；普通配置走 OpenAI 音色名（alloy / nova / echo…）"}),
                "format": (AUDIO_FORMATS, {"default": "mp3"}),
                "sample_rate": ("INT", {"default": 24000, "min": 8000, "max": 48000, "step": 1000}),
                "speech_rate": ("INT", {"default": 0, "min": -50, "max": 100, "step": 5,
                                        "tooltip": "语速，0 为原速；负数变慢，正数变快"}),
                "advanced": ("BOOLEAN", {
                    "default": False,
                    "label_on": "高级参数 开",
                    "label_off": "高级参数 关",
                    "tooltip": "打开后显示额外字段与保存路径",
                }),
                "extra_body": ("STRING", {"default": "{}", "multiline": True,
                                          "tooltip": "额外字段 JSON，会合并进请求体（同名覆盖）"}),
                "filename_prefix": ("STRING", {"default": "api_audio/speech", "multiline": False,
                                               "tooltip": "保存到 output 下的相对路径"}),
            },
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")

    def speak(
        self,
        api_config,
        text,
        model,
        speaker=DEFAULT_SPEAKER,
        format="mp3",
        sample_rate=24000,
        speech_rate=0,
        advanced=False,
        extra_body="{}",
        filename_prefix="api_audio/speech",
    ):
        line = (text or "").strip()
        if not line:
            raise ValueError("text 不能为空：这个节点读的是「文本」框里的内容")

        model_name = pick_model(api_config, "audio", model, "", log)
        if not is_rh(api_config):
            # v2.25.0：普通「配置」节点也能出语音——走 OpenAI 兼容的 /audio/speech
            return self._speak_http(api_config, model_name, line, speaker, format,
                                    sample_rate, speech_rate, extra_body, filename_prefix)
        # v2.26.0：一份 RH 配置可挂四类模型，先取「音频」那一套；生成节点的模型名优先
        cfg = resolve_for(api_config, "audio", model_name)
        path = rh_path(cfg)
        if not path:
            raise ValueError("接的配置不是任务式模型：请选「音频｜Doubao 语音合成 2.0 · rh-doubao-tts-2.0」")

        session = new_session(cfg)
        body = {
            "text": line,
            "speaker": (speaker or DEFAULT_SPEAKER).strip(),
            "format": format,
            "sampleRate": int(sample_rate),
            "speechRate": int(speech_rate),
        }
        merge_json_override(body, extra_body)
        log(f"语音合成：{len(line)} 字 · 音色={body['speaker']} · {format}/{int(sample_rate)}Hz · 语速 {int(speech_rate)}")

        got = rh_run(session, cfg, path, body, expect="语音任务")
        picked = pick_urls(got["results"], "audio") or got["urls"]
        data = download_bytes(session, cfg, picked[0], max_mb=128.0)
        audio = audio_bytes_to_audio(data)

        ext = os.path.splitext(picked[0].split("?")[0])[1] or f".{format}"
        saved = save_bytes(data, prefix=os.path.basename(filename_prefix or "speech"),
                           subdir=os.path.dirname(filename_prefix or ""), ext=ext)
        seconds = float(audio["waveform"].shape[-1]) / max(1, int(audio["sample_rate"]))
        log(f"语音已保存：{saved}（{seconds:.1f}s，{len(data) / 1024:.1f} KB）")
        remember_model("audio", cfg.rh_model or model_name or "rh-doubao-tts-2.0")
        info = f"{saved}\n{picked[0]}\n{seconds:.1f}s / {audio['sample_rate']}Hz"
        return {"ui": {"text": [info]}, "result": (audio, info)}

    def _speak_http(self, api_config, model_name, line, speaker, fmt, sample_rate, speech_rate,
                    extra_body, filename_prefix):
        """非 RunningHub 的配置：POST {base}/audio/speech（OpenAI 兼容 TTS）拿音频字节。"""
        name = (model_name or "gpt-4o-mini-tts").strip()
        voice = (speaker or "").strip()
        if not voice or voice.endswith("_bigtts"):
            voice = "alloy"
        response_format = {"ogg_opus": "opus"}.get(fmt, fmt)
        rate = int(speech_rate or 0)
        speed = 1.0 if rate == 0 else max(0.25, min(4.0, 1 + rate / 100))
        body = {
            "model": name,
            "input": line,
            "voice": voice,
            "response_format": response_format,
            "speed": round(speed, 2),
        }
        merge_json_override(body, extra_body)
        log(f"语音合成（OpenAI 兼容）：{len(line)} 字 · 模型={name} · 音色={voice} · {response_format} · 语速 {body['speed']}")

        session = new_session(api_config)
        data = request_bytes(session, api_config, "POST", api_config.url("/audio/speech"), body)
        audio = audio_bytes_to_audio(data)

        ext = {"wav": ".wav", "pcm": ".pcm", "opus": ".opus", "ogg_opus": ".opus"}.get(response_format, ".mp3")
        saved = save_bytes(data, prefix=os.path.basename(filename_prefix or "speech"),
                           subdir=os.path.dirname(filename_prefix or ""), ext=ext)
        seconds = float(audio["waveform"].shape[-1]) / max(1, int(audio["sample_rate"]))
        log(f"语音已保存：{saved}（{seconds:.1f}s，{len(data) / 1024:.1f} KB）")
        remember_model("audio", name)
        info = f"{saved}\n{seconds:.1f}s / {audio['sample_rate']}Hz · {name} · {voice}"
        return {"ui": {"text": [info]}, "result": (audio, info)}


NODE_CLASS_MAPPINGS = {"DraftbenchSpeech": DraftbenchSpeechNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchSpeech": "CaiZidong视觉工场 语音"}
