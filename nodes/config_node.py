"""节点 1：稿台 配置。"""

from __future__ import annotations

from ..draftbench.config import DEFAULT_BASE_URL, build_config


class DraftbenchConfigNode:
    """把 base_url / 密钥 / 超时 / 重试 / 代理 / 自定义请求头打包成一个对象，
    其余三个节点只需连这一根线，不用重复填 Key。
    """

    CATEGORY = "稿台"
    FUNCTION = "build"
    RETURN_TYPES = ("API_CONFIG",)
    RETURN_NAMES = ("api_config",)
    DESCRIPTION = "配置 OpenAI 兼容接口的地址与密钥，供文本 / 图像 / 视频节点复用。"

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
                    "tooltip": "留空则依次读取环境变量 COMFY_API_KEY / OPENAI_API_KEY",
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
            },
        }

    def build(self, base_url, api_key="", timeout=120, max_retries=2, proxy="", extra_headers="{}", advanced=False):
        cfg = build_config(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
            max_retries=max_retries,
            proxy=proxy,
            extra_headers=extra_headers,
        )
        masked = f"{cfg.api_key[:4]}***{cfg.api_key[-4:]}" if len(cfg.api_key) > 8 else ("已设置" if cfg.api_key else "未设置")
        print(f"[稿台] 配置就绪：{cfg.base_url} | key={masked} | timeout={cfg.timeout}s", flush=True)
        return (cfg,)


NODE_CLASS_MAPPINGS = {"DraftbenchConfig": DraftbenchConfigNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchConfig": "稿台 配置 (Draftbench)"}