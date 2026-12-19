"""节点 1：CaiZidong视觉工场 配置。"""

from __future__ import annotations

from ..draftbench.config import (
    CUSTOM_MODEL,
    DEFAULT_BASE_URL,
    MODEL_KIND_LABELS,
    NO_KEY_NAME,
    NO_MODEL,
    build_config,
    key_name_options,
    model_options,
    resolve_model_choice,
)


class DraftbenchConfigNode:
    """把 base_url / 密钥 / 超时 / 重试 / 代理 / 自定义请求头打包成一个对象，
    其余三个节点只需连这一根线，不用重复填 Key。
    """

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "build"
    RETURN_TYPES = ("API_CONFIG",)
    RETURN_NAMES = ("接口配置",)
    DESCRIPTION = "配置 OpenAI 兼容接口的地址与密钥，并预设文案 / 图像 / 音频 / 视频四类模型，供其余节点复用。"

    @classmethod
    def INPUT_TYPES(cls):
        # 控件顺序已冻结：新增参数一律追加到 optional 末尾，否则旧工作流会错位。
        return {
            "required": {
                "base_url": ("STRING", {
                    "default": DEFAULT_BASE_URL,
                    "multiline": False,
                    "tooltip": "不要带 /chat/completions，形如 https://your-gateway.com/v1",
                }),
            },
            "optional": {
                "api_key": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "留空则依次读取密钥文件、环境变量；填了就只认这里（优先级最高）",
                }),
                "timeout": ("INT", {"default": 120, "min": 5, "max": 1800, "step": 5, "tooltip": "单次请求超时（秒）"}),
                "max_retries": ("INT", {"default": 2, "min": 0, "max": 10, "step": 1, "tooltip": "429 / 5xx / 网络抖动时的重试次数"}),
                "proxy": ("STRING", {"default": "", "multiline": False, "tooltip": "如 http://127.0.0.1:7890，留空为直连"}),
                "extra_headers": ("STRING", {
                    "default": "{}",
                    "multiline": True,
                    "tooltip": "附加请求头 JSON 对象，例如 {\"X-Api-Version\":\"1\"}",
                }),
                "advanced": ("BOOLEAN", {
                    "default": False,
                    "label_on": "高级参数 开",
                    "label_off": "高级参数 关",
                    "tooltip": "打开后显示超时、重试、代理、附加请求头",
                }),
                # v2.0.3 追加在末尾：老工作流的控件位置不受影响
                "api_key_file": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "密钥文件路径，如 D:\\keys\\gateway.txt。留空则依次找包目录 api_key.txt、ComfyUI 根目录 .draftbench_key、~/.draftbench/api_key",
                }),
                # v2.1.0：按名称选密钥文件里的整条配置（接口地址 + 密钥）
                "key_name": ("COMBO", {
                    "options": key_name_options(),
                    "default": NO_KEY_NAME,
                    "tooltip": "从密钥文件里选一条配置，接口地址与密钥一起生效；选了之后节点里的「接口地址」会被该条目覆盖",
                }),
                # v2.16.0：三个模型在这里一次选好，生成节点留空就用它；生成节点填了以生成节点为准
                "text_model": ("COMBO", {
                    "options": model_options("text"),
                    "default": NO_MODEL,
                    "tooltip": "文本节点留空「模型名」时用这个；文本节点自己填了就以文本节点为准",
                }),
                "image_model": ("COMBO", {
                    "options": model_options("image"),
                    "default": NO_MODEL,
                    "tooltip": "图像节点留空「模型名」时用这个；图像节点自己填了就以图像节点为准",
                }),
                "video_model": ("COMBO", {
                    "options": model_options("video"),
                    "default": NO_MODEL,
                    "tooltip": "视频节点留空「模型名」时用这个；视频节点自己填了就以视频节点为准",
                }),
                "text_model_custom": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "文本模型选「自定义…」时手填模型名，例如 gpt-6-sol",
                }),
                "image_model_custom": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "图像模型选「自定义…」时手填模型名，例如 gpt-image-2.6-flare",
                }),
                "video_model_custom": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "视频模型选「自定义…」时手填模型名，例如 doubao-seedance-2-5-flash-261115-r2v",
                }),
                # v2.25.0：第四类——音频模型（语音 / 歌曲节点留空时取它）
                "audio_model": ("COMBO", {
                    "options": model_options("audio"),
                    "default": NO_MODEL,
                    "tooltip": "语音 / 歌曲节点留空「模型名」时用这个；节点自己填了就以节点为准",
                }),
                "audio_model_custom": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "音频模型选「自定义…」时手填模型名，例如 rh-doubao-tts-2.0",
                }),
            },
        }

    def build(
        self,
        base_url,
        api_key="",
        timeout=120,
        max_retries=2,
        proxy="",
        extra_headers="{}",
        advanced=False,
        api_key_file="",
        key_name=NO_KEY_NAME,
        text_model=NO_MODEL,
        image_model=NO_MODEL,
        video_model=NO_MODEL,
        text_model_custom="",
        image_model_custom="",
        video_model_custom="",
        audio_model=NO_MODEL,
        audio_model_custom="",
    ):
        cfg = build_config(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
            max_retries=max_retries,
            proxy=proxy,
            extra_headers=extra_headers,
            key_file=api_key_file,
            key_name=key_name,
        )
        # v2.16.0 起把模型挂到配置对象上，生成节点留空时取用；v2.25.0 补齐音频这一类
        picked = {
            "text": resolve_model_choice(text_model, text_model_custom),
            "image": resolve_model_choice(image_model, image_model_custom),
            "video": resolve_model_choice(video_model, video_model_custom),
            "audio": resolve_model_choice(audio_model, audio_model_custom),
        }
        cfg.models = {k: v for k, v in picked.items() if v}
        masked = f"{cfg.api_key[:4]}***{cfg.api_key[-4:]}" if len(cfg.api_key) > 8 else ("已设置" if cfg.api_key else "未设置")
        source = cfg.api_key_source or "未找到"
        print(
            f"[CaiZidong视觉工场] 配置就绪：{cfg.base_url} | key={masked}（来源：{source}） | timeout={cfg.timeout}s",
            flush=True,
        )
        if key_name and key_name != NO_KEY_NAME:
            names = key_name_options(api_key_file)
            if key_name not in names:
                print(
                    f"[CaiZidong视觉工场] 提示：密钥文件里没有 Key名称「{key_name}」，已回退到其它来源。"
                    f"当前可用：{'、'.join(n for n in names if n != NO_KEY_NAME) or '无'}",
                    flush=True,
                )
        if not cfg.api_key:
            print(
                "[CaiZidong视觉工场] 提示：没读到密钥。可在节点里填、填「密钥文件」路径，"
                "或在启动 ComfyUI 前设置环境变量 COMFY_API_KEY。",
                flush=True,
            )
        if cfg.models:
            summary = "、".join(f"{MODEL_KIND_LABELS[k]} {v}" for k, v in cfg.models.items())
            print(f"[CaiZidong视觉工场] 模型预设：{summary}（生成节点自己填了模型时以生成节点为准）", flush=True)
        return (cfg,)


NODE_CLASS_MAPPINGS = {"DraftbenchConfig": DraftbenchConfigNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchConfig": "CaiZidong视觉工场 配置"}