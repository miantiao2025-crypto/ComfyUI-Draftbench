"""节点 2：调用大语言模型生成文本（支持可选图像 / 视频输入）。"""

from __future__ import annotations

import math

from ..draftbench.compat import is_slim_model, remember_slim_model
from ..draftbench.config import DEFAULT_TEXT_MODEL, merge_json_override, pick_model, remember_model
from ..draftbench.http_api import APIError, log, new_session, request_json
from ..draftbench.media import (
    frames_to_data_uris,
    image_batch_to_data_uris,
    sample_video_frames,
    video_to_bytes,
)
from ..draftbench.mentions import resolve_with_log
from ..draftbench.parsing import extract_error, extract_text
from ..draftbench.rh_client import resolve_for
from ..draftbench.usage import usage_line


class DraftbenchTextNode:
    """OpenAI 兼容 /chat/completions 的封装。

    多模态规则：
    - image 走 image_url（多张图会按 batch 拆成多个 part）
    - video 默认均匀抽帧后按图片送入，兼容所有视觉模型；
      选「原视频编码」则直接塞 video_url，需要网关支持（Qwen-VL 等）。
    """

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "generate"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("文本",)
    OUTPUT_NODE = False
    DESCRIPTION = "调用大语言模型生成文案，可附带图像与视频作为上下文。"

    @classmethod
    def INPUT_TYPES(cls):
        # 控件顺序已冻结：新增参数一律追加到 optional 末尾，否则旧工作流会错位。
        return {
            "required": {
                "api_config": ("API_CONFIG",),
                "prompt": ("STRING", {"default": "", "multiline": True, "dynamicPrompts": True}),
                "model": ("STRING", {"default": "", "multiline": False, "tooltip": "留空 = 用配置节点上选的「文本模型」；这里填了就以这里为准"}),
            },
            "optional": {
                "system_prompt": ("STRING", {"default": "", "multiline": True}),
                "image": ("IMAGE", {"tooltip": "可选，多图会作为多帧上下文送给视觉模型"}),
                "video": ("VIDEO", {"tooltip": "可选，来自 Load Video 等节点"}),
                "video_path": ("STRING", {"default": "", "multiline": False, "tooltip": "也可直接给视频文件路径，VIDEO 接口没接时用它"}),
                "video_mode": (["均匀抽帧", "原视频编码"], {"default": "均匀抽帧"}),
                "max_frames": ("INT", {"default": 6, "min": 1, "max": 32, "step": 1}),
                "frame_max_side": ("INT", {"default": 768, "min": 256, "max": 2048, "step": 64}),
                "image_detail": (["auto", "low", "high"], {"default": "auto"}),
                "temperature": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 2.0, "step": 0.05}),
                "top_p": ("FLOAT", {"default": 1.0, "min": 0.01, "max": 1.0, "step": 0.01}),
                "max_tokens": ("INT", {"default": 2048, "min": -1, "max": 65536, "step": 64, "tooltip": "-1 表示不传该字段"}),
                "seed": ("INT", {"default": -1, "min": -1, "max": 2**31 - 1, "tooltip": "-1 表示不传"}),
                "extra_body": ("STRING", {"default": "{}", "multiline": True, "tooltip": "合并进请求体的额外字段 JSON"}),
                "advanced": ("BOOLEAN", {
                    "default": False,
                    "label_on": "高级参数 开",
                    "label_off": "高级参数 关",
                    "tooltip": "打开后显示抽帧、top_p、max_tokens、seed、extra_body 等调试项",
                }),
            },
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return math.nan  # 每次执行都真实调用接口，不做缓存命中

    def generate(
        self,
        api_config,
        prompt,
        model,
        system_prompt="",
        image=None,
        video=None,
        video_path="",
        video_mode="均匀抽帧",
        max_frames=6,
        frame_max_side=768,
        image_detail="auto",
        temperature=0.7,
        top_p=1.0,
        max_tokens=2048,
        seed=-1,
        extra_body="{}",
        advanced=False,
    ):
        text_prompt = (prompt or "").strip()
        if not text_prompt and image is None and video is None and not video_path:
            raise ValueError("prompt 为空，且没有连接任何图像 / 视频输入")

        # v2.16.0：生成节点填了模型就以它为准；留空才取配置节点上的文本模型
        model = pick_model(api_config, "text", model, DEFAULT_TEXT_MODEL, log)
        # v2.26.0：一份 RH 配置可挂四类模型，文本这一类可能单独指定过（还在 llm 域名下）
        api_config = resolve_for(api_config, "text", model)

        # 提示词里的 @图N / @视频N：先按实际接入数量规范化并校验
        image_count = 0
        if image is not None and hasattr(image, "shape"):
            image_count = int(image.shape[0]) if image.ndim == 4 else 1
        text_prompt = resolve_with_log(
            text_prompt,
            {"图": image_count, "视频": 1 if (video is not None or (video_path or "").strip()) else 0},
            log,
        )

        parts: list[dict] = []

        if image is not None:
            for uri in image_batch_to_data_uris(image):
                part = {"type": "image_url", "image_url": {"url": uri}}
                if image_detail != "auto":
                    part["image_url"]["detail"] = image_detail
                parts.append(part)

        has_video = video is not None or bool((video_path or "").strip())
        if has_video:
            if video_mode == "原视频编码":
                raw = video_to_bytes(video, video_path)
                if raw is None:
                    raise ValueError("未能读取视频内容，请检查 video / video_path")
                parts.append({"type": "video_url", "video_url": {"url": _as_data_uri(raw, "video/mp4")}})
                log(f"视频以原文件编码送入（{len(raw) / 1024 / 1024:.2f} MB）")
            else:
                frames, duration = sample_video_frames(video, video_path, max_frames=max_frames, max_side=frame_max_side)
                if not frames:
                    raise ValueError("未能从视频中解码出任何帧，请检查文件格式")
                for uri in frames_to_data_uris(frames):
                    parts.append({"type": "image_url", "image_url": {"url": uri}})
                log(f"视频抽帧 {len(frames)} 张（时长约 {duration:.1f}s）")

        if text_prompt:
            parts.append({"type": "text", "text": text_prompt})

        if len(parts) == 1 and parts[0]["type"] == "text":
            user_content = text_prompt  # 纯文本时用最朴素的格式，兼容性最好
        else:
            user_content = parts

        messages: list[dict] = []
        sys_text = (system_prompt or "").strip()
        if sys_text:
            messages.append({"role": "system", "content": sys_text})
        messages.append({"role": "user", "content": user_content})

        payload: dict = {
            "model": (model or "").strip(),
            "messages": messages,
            "stream": False,
        }

        # 已知不收采样参数的模型，直接把后面这些跳过，省掉一次必然失败的往返
        slim_mode = is_slim_model(payload["model"])

        if slim_mode:
            log(f"「{payload['model']}」已记录为只收 model/messages，跳过采样参数")
        else:
            payload["temperature"] = float(temperature)
            # top_p=1.0 与不传完全等价，但推理类模型（reasoning_effort 生效时）会以 400 直接拒绝，
            # 所以只有用户真的调低过才发送。
            if float(top_p) < 0.999:
                payload["top_p"] = float(top_p)
            if int(max_tokens) > 0:
                payload["max_tokens"] = int(max_tokens)
            if int(seed) >= 0:
                payload["seed"] = int(seed)
        merge_json_override(payload, extra_body)

        session = new_session(api_config)
        url = api_config.url("/chat/completions")
        log(f"文本请求 → {url} | model={payload['model']}")
        resp = _post_chat(session, api_config, url, payload)

        text = extract_text(resp)
        if not text:
            raise RuntimeError(f"响应里没有取到文本内容：{extract_error(resp)}")

        line = usage_line(resp.get("usage") if isinstance(resp, dict) else None, "文本")
        if line:
            log(line)

        # v2.17.0：跑通了就把模型名记进下拉，下次不用手打
        remember_model("text", payload.get("model"))

        return {"ui": {"text": [text]}, "result": (text,)}


def _as_data_uri(data: bytes, mime: str) -> str:
    import base64

    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


# 上游用这些词拒绝采样参数时，说明该模型不接受 temperature / top_p / max_tokens 等，
# 此时退化成最简请求再试一次，避免整个工作流因参数兼容性中断。
_STRIP_HINTS = (
    "reasoning_effort",
    "drop_params",
    "unsupported parameter",
    "unsupported param",
    "only supports",
    "not support",
    "does not support",
)
_SLIM_KEYS = ("model", "messages", "stream")


def _post_chat(session, api_config, url, payload):
    try:
        return request_json(session, api_config, "POST", url, payload)
    except APIError as exc:
        text = str(exc)
        low = text.lower()
        if exc.status == 400 and any(h in low for h in _STRIP_HINTS):
            slim = {k: v for k, v in payload.items() if k in _SLIM_KEYS}
            log("该模型不接受当前采样参数，去掉 temperature/top_p/max_tokens/seed 后重试一次")
            try:
                resp = request_json(session, api_config, "POST", url, slim)
            except APIError as exc2:
                raise APIError(
                    "网关拒绝了这次文本请求，去掉采样参数后仍然失败。"
                    "常见原因：模型名写错、该模型是推理模型需要 reasoning_effort、"
                    f"或账号无此模型权限。原始信息：{exc2}"
                ) from exc2
            # 记下来，下次同一个模型直接走最简请求，不再先失败一次
            if remember_slim_model(payload.get("model")):
                log(f"已记住「{payload.get('model')}」不接受采样参数，后续请求不再发送")
            return resp
        raise


NODE_CLASS_MAPPINGS = {"DraftbenchText": DraftbenchTextNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchText": "CaiZidong视觉工场 文本生成"}