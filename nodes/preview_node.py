"""节点 6：预览 / 暂存节点。

把收到的文本或图像缓存下来再原样输出。上游断开、被 bypass 或者这次没跑，
节点仍然输出上一次的内容——相当于给「生成结果」加了一层暂存，下游不必跟着断。

开关：keep_last
- 开（默认）：收到新内容就更新缓存，没收到就吐缓存；
- 关：完全不碰缓存，收到什么出什么，没收到就是空——行为等同直的连线。
"""

from __future__ import annotations

import torch

from ..draftbench import preview_cache as pv
from ..draftbench.http_api import log
from ..draftbench.media import save_preview_ui


class DraftbenchPreviewNode:
    """文本 / 图像的暂存与预览，输入断开也能继续输出上次内容。"""

    CATEGORY = "稿台"
    FUNCTION = "cache"
    NO_ADVANCED = True  # 这个节点没有「高级参数」分组，order_test 会跳过
    # 它是「终点」：即使下游没接任何节点，工作流也算有输出（否则会报「提示无输出」），
    # 同时保证上游断开时它仍然被执行、把缓存吐出来。
    OUTPUT_NODE = True
    RETURN_TYPES = ("STRING", "IMAGE", "STRING")
    RETURN_NAMES = ("text", "images", "status")
    DESCRIPTION = (
        "接收文本 / 图像，缓存后原样输出。开了「保留上次内容」时，即使上游断开或没执行，"
        "也会继续输出上一次收到的内容，方便把生成结果先存住再往下接。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "keep_last": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "label_on": "保留上次内容",
                        "label_off": "不保留（断开即空）",
                        "tooltip": "开启后没收到新内容时输出缓存；关闭后行为等同普通连线",
                    },
                ),
            },
            "optional": {
                "text": ("STRING", {"forceInput": True, "tooltip": "接文本节点的输出（可选）"}),
                "image": ("IMAGE", {"tooltip": "接图像节点的输出（可选，多张会整批缓存）"}),
                "clear_cache": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "label_on": "本次执行清空缓存",
                        "label_off": "正常执行",
                        "tooltip": "打钩跑一次会把缓存删掉，跑完自动取消",
                    },
                ),
            },
            "hidden": {"unique_id": "UNIQUE_ID"},
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # 上游断开时也要执行，否则拿不到缓存
        return float("nan")

    def cache(
        self,
        keep_last=True,
        text=None,
        image=None,
        clear_cache=False,
        unique_id=None,
        **kwargs,
    ):
        key = str(unique_id or "shared")

        if clear_cache:
            pv.clear(key)
            log("预览节点：缓存已清空")
            return {
                "ui": pv.save_ui(key, {"text": [""], "draftbench_clear": [True]}),
                "result": ("", pv.empty_image(), "缓存已清空"),
            }

        incoming_text = text.strip() if isinstance(text, str) and text.strip() else ""
        incoming_images = (
            image if torch.is_tensor(image) and image.ndim >= 3 and int(image.shape[0]) > 0 else None
        )

        if keep_last:
            entry = pv.store(key, incoming_text or None, incoming_images)
        else:
            entry = {
                "text": incoming_text,
                "images": incoming_images,
                "updated": 0.0,
            }

        out_text = entry.get("text") or ""
        out_images = entry.get("images")
        if not torch.is_tensor(out_images) or int(out_images.shape[0]) == 0:
            out_images = pv.empty_image()

        log(
            "预览节点："
            + ("本次写入 " if (incoming_text or incoming_images is not None) else "无新输入，")
            + f"输出 文本 {len(out_text)} 字 / 图像 {int(out_images.shape[0])} 张"
        )

        status = self._status(keep_last, incoming_text, incoming_images, entry)
        ui = {"text": [out_text], "draftbench_status": [status]}
        if int(out_images.shape[0]) > 0:
            ui["images"] = self._ui(out_images)
        # 落一份面板数据：刷新页面后前端能取回来重新显示，不用再跑一遍
        pv.save_ui(key, ui)
        return {"ui": ui, "result": (out_text, out_images, status)}

    # ------------------------------------------------------------------ 状态文案
    @staticmethod
    def _status(keep_last, incoming_text, incoming_images, entry) -> str:
        got = []
        if incoming_text:
            got.append(f"文本 {len(incoming_text)} 字")
        if incoming_images is not None:
            got.append(f"图像 {int(incoming_images.shape[0])} 张")

        if not keep_last:
            if got:
                return "未开启保留：" + "、".join(got)
            return "未开启保留，本次没有输入 → 输出为空"

        if got:
            return "已缓存：" + "、".join(got)
        if entry.get("updated"):
            return f"无新输入，输出来自缓存（{pv.stamp(entry['updated'])}）"
        return "无输入，缓存为空"

    # ComfyUI 侧把 ui 里的图片显示成缩略图
    def _ui(self, images):
        return save_preview_ui(images, subdir="draftbench_preview")


NODE_CLASS_MAPPINGS = {"DraftbenchPreview": DraftbenchPreviewNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchPreview": "稿台 预览 (Draftbench)"}