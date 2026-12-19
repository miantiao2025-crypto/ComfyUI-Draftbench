"""ComfyUI-Draftbench

一组通过 OpenAI 兼容接口调用外部模型的节点：
1. CaiZidong视觉工场 配置（接口 / 密钥 / 文本·图像·视频模型）
2. 文本生成（可选图像 / 视频输入）
3. 图像生成（可选参考图，多图动态接入）
4. 视频生成（多图含首尾帧 / 多视频 / 多音频，动态接入）
5. 提示词（@ 素材）：写提示词时用 @图1 / @视频1 引用接入的素材
6. 预览：暂存文本 / 图像，可保持上次内容
7. 设计稿导出：透明背景图 → .psd / .ai，带浏览器下载按钮
8. 长图拼接：一张 N 连图沿竖缝切开，纵向拼成详情页长图
9. 版式框：画布上框位置 → `<bbox>` 提示词 + 等大透明标记图（markup）
10. 排版合成：把素材按版式坐标贴到底图上，可导出分层设计稿
11. 宫格拼图：多张图自动排成 N 宫格，只按最长边定分辨率，透明处可铺底色
12. 画幅：一个宽高比 + 图像分辨率 / 视频清晰度，统一喂给图像与视频节点
13. RH 配置：RunningHub（runninghub.ai）23 个模型内置清单，选定即给出接口路径与请求体模板
14. 语音：文字转语音（RH · Doubao 语音合成 2.0），输出原生 AUDIO
15. 歌曲：歌词 + 风格生成歌曲（RH · Suno v5），一单 2 首 + 2 张封面
"""

from .nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

__version__ = "2.26.0"

# 前端扩展：中文控件名 + 按模式折叠无关参数
WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY", "__version__"]

# 下载路由：导出节点存好的 .psd / .ai 通过 /draftbench/download 直接落到浏览器
try:
    from .draftbench.download import register_routes as _register_download_routes

    _DOWNLOAD_ROUTES = _register_download_routes()
except Exception as _exc:  # 单测 / 非 ComfyUI 环境
    _DOWNLOAD_ROUTES = False
    print(f"[CaiZidong视觉工场] 下载路由未注册：{_exc}", flush=True)

# 预览面板回读路由：刷新页面后 /draftbench/preview_state 把上次的文本取回来
try:
    from .draftbench.preview_api import register_routes as _register_preview_routes

    _PREVIEW_ROUTES = _register_preview_routes()
except Exception as _exc:  # 单测 / 非 ComfyUI 环境
    _PREVIEW_ROUTES = False
    print(f"[CaiZidong视觉工场] 预览状态路由未注册：{_exc}", flush=True)

# 密钥条目路由：/draftbench/keys 把「Key名称」下拉的候选给前端
try:
    from .draftbench.keyfile_api import register_routes as _register_key_routes

    _KEY_ROUTES = _register_key_routes()
except Exception as _exc:  # 单测 / 非 ComfyUI 环境
    _KEY_ROUTES = False
    print(f"[CaiZidong视觉工场] 密钥条目路由未注册：{_exc}", flush=True)

print(f"[CaiZidong视觉工场] 已加载 {len(NODE_CLASS_MAPPINGS)} 个节点 (v{__version__})", flush=True)