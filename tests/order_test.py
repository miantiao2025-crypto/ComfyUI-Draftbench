"""检查控件顺序：已有控件的位置不许动，新控件只能追加在 advanced 之后。"""

import importlib.util
import os
import sys

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else r"I:\ComfyUI\ComfyUI")

spec = importlib.util.spec_from_file_location("pkg_order", os.path.join(PKG, "__init__.py"), submodule_search_locations=[PKG])
mod = importlib.util.module_from_spec(spec)
sys.modules["pkg_order"] = mod
spec.loader.exec_module(mod)

# v1.3 起允许出现在 advanced 之后的追加项
TAIL_ALLOWED = {"aspect", "generate_audio", "media_layout", "video_urls", "audio_urls", "custom_width", "custom_height", "transparent", "markup", "resume_task_id", "api_key_file", "key_name", "auto_upload"}
# v2.11.0 起版式框宽高比以纯接入点（forceInput，不占控件位）追加到图像节点末尾
TAIL_ALLOWED |= {"layout_ratio"}
# v2.6.0 起提示词节点在 advanced 之后追加补充提示词框（prompt_in / prompt_in_2 … prompt_in_10）
TAIL_ALLOWED |= {"prompt_in"} | {f"prompt_in_{i}" for i in range(2, 11)}

# v2.14.0 起画幅节点把分辨率 / 清晰度也以纯接入点追加到图像与视频节点末尾
TAIL_ALLOWED |= {"resolution_in", "aspect_in", "size_in"}
# v2.16.0 起配置节点在末尾追加三类模型选择 + 三个自定义模型框
TAIL_ALLOWED |= {"text_model", "image_model", "video_model",
                 "text_model_custom", "image_model_custom", "video_model_custom"}
# v2.20.0 起 RH 配置节点在 advanced 之后追加密钥文件、Key名称与模板开关
TAIL_ALLOWED |= {"api_key_file", "key_name", "show_template"}
# v2.24.0 起 RH 配置节点末尾追加站点选择
TAIL_ALLOWED |= {"site"}
# v2.25.0 起配置节点末尾追加音频模型与自定义音频模型
TAIL_ALLOWED |= {"audio_model", "audio_model_custom"}
# v2.22.0 起语音 / 歌曲节点在 advanced 之后追加额外字段与保存路径
TAIL_ALLOWED |= {"extra_body", "filename_prefix", "cover_prefix"}

ok = True
for name, cls in mod.NODE_CLASS_MAPPINGS.items():
    if getattr(cls, "NO_ADVANCED", False):
        print(f"{name:16} 无 advanced 分组，跳过顺序检查")
        continue
    optional = list(cls.INPUT_TYPES()["optional"])
    flag = "advanced" in optional
    tail = optional[optional.index("advanced") + 1:] if flag else []
    bad = [k for k in tail if k not in TAIL_ALLOWED]
    print(f"{name:16} 可选 {len(optional):2} 项  含 advanced={flag}  advanced 之后={tail}")
    if not flag or bad:
        ok = False
        if bad:
            print(f"  !! 这些控件插到了 advanced 之后，会导致旧工作流错位：{bad}")

# 函数签名必须能接住 advanced（否则 ComfyUI 传参会 TypeError）
import inspect

for name, cls in mod.NODE_CLASS_MAPPINGS.items():
    if getattr(cls, "NO_ADVANCED", False):
        continue
    sig = inspect.signature(getattr(cls(), cls.FUNCTION))
    has = "advanced" in sig.parameters or any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values())
    print(f"{name:16} 执行函数 {cls.FUNCTION} 接受 advanced = {has}")
    if not has:
        ok = False

print("\nWEB_DIRECTORY =", mod.WEB_DIRECTORY, "| 目录存在 =", os.path.isdir(os.path.join(PKG, "web")))
print("\n顺序检查通过。" if ok else "\n顺序检查失败。")
sys.exit(0 if ok else 1)