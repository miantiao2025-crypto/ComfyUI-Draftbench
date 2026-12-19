"""节点 3：调用生图模型生成图像（支持可选参考图）。"""

from __future__ import annotations

import io
import math
import re
import time
from typing import Any

import torch

from ..draftbench.compat import is_slim_model, prefers_json_upload, remember_json_upload, remember_slim_model
from ..draftbench.config import DEFAULT_IMAGE_MODEL, merge_json_override, pick_model, remember_model
from ..draftbench.http_api import APIError, download_bytes, log, new_session, request_json, request_multipart
from ..draftbench.media import (
    bytes_to_tensor,
    bytes_to_tensor_with_mask,
    ensure_rgb,
    image_batch_to_data_uris,
    save_preview_ui,
    tensor_to_pil,
)
from ..draftbench.mentions import resolve_with_log
from ..draftbench.parsing import extract_b64, extract_error, extract_status, extract_task_id, extract_url
from ..draftbench.rh_client import image_body, is_rh, pick_urls, resolve_for, rh_path, run as rh_run, tier_of
from ..draftbench.sizing import ASPECT_RATIOS, CUSTOM, ignored_custom, resolve_size
from ..draftbench.usage import usage_line


class DraftbenchImageNode:
    """OpenAI 兼容 /images/generations（文生图）与 /images/edits（图生图）。

    有参考图时自动走 multipart 的 edits 接口，无参考图走 generations。
    两种模式都支持用 endpoint 手动指定路径，应对不走标准路由的中转站。
    """

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "generate"
    RETURN_TYPES = ("IMAGE", "STRING", "MASK")
    RETURN_NAMES = ("图像", "说明", "透明蒙版")
    DESCRIPTION = "调用生图模型出图，可传入参考图做图生图；开了透明背景会多出一路透明蒙版。"

    @classmethod
    def INPUT_TYPES(cls):
        # 控件顺序已冻结：ComfyUI 按位置序列化控件值，新增参数一律追加到 optional 末尾，
        # 否则旧工作流会整体错位一格（数值落到相邻控件上，表现为 int 转换失败）。
        return {
            "required": {
                "api_config": ("API_CONFIG",),
                "prompt": ("STRING", {"default": "", "multiline": True, "dynamicPrompts": True}),
                "model": ("STRING", {"default": "", "multiline": False, "tooltip": "留空 = 用配置节点上选的「图像模型」；这里填了就以这里为准（如 gpt-image-2.6-flare / seedream-3.0）"}),
            },
            "optional": {
                "image": ("IMAGE", {"tooltip": "可选参考图；接上一张后会自动长出下一个图像接入点，可叠多张"}),
                "negative_prompt": ("STRING", {"default": "", "multiline": True, "tooltip": "OpenAI 官方不支持，多数国产网关支持；留空则不发送"}),
                "size": (list(ASPECT_RATIOS) + [CUSTOM], {
                    "default": "1:1",
                    "tooltip": "宽高比。想自己定像素就在底部的「自定义宽 / 自定义高」两个框里填",
                }),
                "resolution": ("FLOAT", {
                    "default": 1.0,
                    "min": 0.25,
                    "max": 8.0,
                    "step": 0.05,
                    "tooltip": "1 = 1024px 基准，按面积等比换算；实际宽高自动取最近的 16 的倍数",
                }),
                "n": ("INT", {"default": 1, "min": 1, "max": 4, "step": 1}),
                "quality": (["auto", "low", "medium", "high", "standard", "hd"], {"default": "auto"}),
                "response_format": (["auto", "b64_json", "url"], {"default": "auto", "tooltip": "unknown 时让服务端按默认返回"}),
                "seed": ("INT", {"default": -1, "min": -1, "max": 2**31 - 1}),
                "endpoint": ("STRING", {"default": "", "multiline": False, "tooltip": "留空自动选择；可填 /images/generations 等相对路径"}),
                "extra_body": ("STRING", {"default": "{}", "multiline": True, "tooltip": "额外字段 JSON，如图生图的 strength"}),
                "advanced": ("BOOLEAN", {
                    "default": False,
                    "label_on": "高级参数 开",
                    "label_off": "高级参数 关",
                    "tooltip": "打开后显示尺寸微调、画质、返回格式、seed、自定义端点、extra_body",
                }),
                "custom_width": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 8192,
                    "step": 8,
                    "tooltip": "自定义宽度（像素）。只有宽高比选「自定义」时才生效；0 表示不用",
                }),
                "custom_height": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 8192,
                    "step": 8,
                    "tooltip": "自定义高度（像素）。只有宽高比选「自定义」时才生效；0 表示不用",
                }),
                "transparent": ("BOOLEAN", {
                    "default": False,
                    "label_on": "透明背景 开",
                    "label_off": "透明背景 关",
                    "tooltip": "只有支持透明背景的模型生效（如 gpt-image 系列），会额外发 background=transparent + output_format=png；"
                               "透明通道从「透明蒙版」输出，接给设计稿导出节点即可存 PSD / AI",
                }),
                "markup": ("IMAGE", {
                    "tooltip": "版式标记图（接「CaiZidong视觉工场 版式框」的 markup）：与原图等大的透明 PNG，"
                               "非透明处表示可编辑区域，按 markup 字段发给 gpt-image 系列；网关不认时会自动去掉重试",
                }),
                # v2.11.0：版式框的宽高比用它直接接进来（纯 STRING 接入点，不受下拉框转换限制）
                "layout_ratio": ("STRING", {
                    "forceInput": True,
                    "tooltip": "接「CaiZidong视觉工场 版式框」或「CaiZidong视觉工场 画幅」的「宽高比」输出（如 9:16）：接上后出图比例直接跟随它，"
                               "「宽高比」下拉会被忽略并收起",
                }),
                # v2.14.0：画幅节点把图像分辨率也一并接进来
                "resolution_in": ("FLOAT", {
                    "forceInput": True,
                    "tooltip": "接「CaiZidong视觉工场 画幅」的「图像分辨率」输出（1.0 = 1024px 基准）：接上后「分辨率」按它算，"
                               "面板上的数值会被忽略并收起",
                }),
            },
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return math.nan

    def generate(
        self,
        api_config,
        prompt,
        model,
        image=None,
        negative_prompt="",
        size="1:1",
        resolution=1.0,
        custom_size="",  # v1.5.7 起控件已移除，保留形参只为兼容旧工作流直接提交的请求
        n=1,
        quality="auto",
        response_format="auto",
        seed=-1,
        endpoint="",
        extra_body="{}",
        advanced=False,
        custom_width=0,
        custom_height=0,
        transparent=False,
        markup=None,
        layout_ratio="",
        resolution_in=0.0,
        **kwargs,
    ):
        text_prompt = (prompt or "").strip()
        if not text_prompt:
            hint = ""
            neg = (negative_prompt or "").strip()
            if neg:
                hint = f"。检测到「反向提示词」里有内容「{neg[:24]}」，是不是填错框了？"
            raise ValueError(f"prompt（提示词）不能为空{hint}")

        # 前端动态长出来的 image_2 / image_3 … 会以 kwargs 形式传进来
        image = self._merge_reference_images(image, kwargs)

        # 提示词里的 @图N：按实际接入张数规范化并校验
        ref_count = int(image.shape[0]) if (image is not None and hasattr(image, "shape")) else 0
        text_prompt = resolve_with_log(text_prompt, {"图": ref_count}, log)

        # v2.14.0：画幅节点接进来时，分辨率以它为准（1.0 = 1024px 基准）
        bound_res = float(resolution_in or 0.0)
        if bound_res > 0 and abs(bound_res - float(resolution or 1.0)) > 1e-6:
            log(f"分辨率跟随画幅节点：{bound_res:g}K（面板上的 {float(resolution or 1.0):g}K 已忽略）")
            resolution = bound_res

        final_size = resolve_size(size, resolution, custom_size, custom_width, custom_height)
        # v2.11.0：版式框把宽高比接进来时，以版式框为准，下拉框的值不再参与
        bound_ratio = str(layout_ratio or "").strip()
        if bound_ratio:
            if bound_ratio in ASPECT_RATIOS:
                if bound_ratio != str(size).strip():
                    log(f"宽高比跟随版式框：{bound_ratio}（面板上的「{size}」已忽略）")
                final_size = resolve_size(bound_ratio, resolution)
            else:
                log(f"宽高比接入值「{bound_ratio}」认不出，仍按面板设置 {size} 出图")
        ignored = ignored_custom(size, custom_width, custom_height, custom_size)
        if ignored:
            log(f"提示：{ignored}")
        if final_size and bound_ratio in ASPECT_RATIOS:
            log(f"尺寸换算：版式框 {bound_ratio} @ {float(resolution):g}K → {final_size}")
        elif final_size and str(size).strip() == CUSTOM:
            w, h = (int(v) for v in final_size.split("x"))
            log(f"自定义尺寸：{int(custom_width) or w}x{int(custom_height) or h} → {final_size}")
        elif final_size and str(size).strip() in ASPECT_RATIOS:
            log(f"尺寸换算：{size} @ {float(resolution):g}K → {final_size}")

        # 尺寸原样透传：中转站基本都按你填的值出图（实测 768x1024 也照做），
        # 只有直连 OpenAI 官方时才必须用 1024x1024 / 1024x1536 / 1536x1024
        if final_size:
            try:
                w, h = (int(v) for v in final_size.split("x"))
                megapixels = w * h / 1_000_000
                if megapixels > 2.5:
                    log(
                        f"提示：{final_size} 约 {megapixels:.1f}MP，慢模型容易触发网关 504 超时，"
                        "可先把分辨率降到 1K 试通再往上加"
                    )
            except ValueError:
                pass
        session = new_session(api_config)

        # v2.16.0：生成节点填了模型就以它为准；留空才取配置节点上的图像模型
        model_name = pick_model(api_config, "image", model, DEFAULT_IMAGE_MODEL, log)

        # 版式标记图：gpt-image 系列认 markup 字段（与原图等大的透明 PNG，
        # 非透明处 = 可编辑区域）。只走 JSON + base64，multipart 里塞不进去。
        markup_uri = ""
        markup_state = {"on": False}
        if torch.is_tensor(markup) and markup.ndim >= 3 and int(markup.shape[0]) > 0:
            import base64

            buf = io.BytesIO()
            tensor_to_pil(markup[0]).save(buf, format="PNG")
            markup_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
            markup_state["on"] = True
            mark_w, mark_h = int(markup.shape[2]), int(markup.shape[1])
            log(f"版式标记图：{mark_w}x{mark_h}，按 markup 字段发送")
            # 标记图与出图比例不一致时提醒一句：模型会把标记图拉伸到出图尺寸
            if final_size:
                try:
                    out_w, out_h = (int(v) for v in final_size.split("x"))
                    if abs(mark_w / mark_h - out_w / out_h) > 0.01:
                        log(
                            f"提示：标记图 {mark_w}x{mark_h} 与出图 {final_size} 比例不一致，"
                            "标记框位置会被拉伸；把版式框的「画布比例 / 分辨率」和这里对齐即可"
                        )
                except (ValueError, ZeroDivisionError):
                    pass

        def attach_markup(body: dict[str, Any]) -> dict[str, Any]:
            payload = dict(body)
            if markup_state["on"] and markup_uri:
                payload["markup"] = markup_uri
            return payload

        def build_common(extra_lean: bool = False):
            """返回 (请求体基础字段, 被跳过的参数名)。extra_lean 用于 400 后重试。"""
            slim = is_slim_model(model_name)
            body: dict[str, Any] = {"model": model_name, "prompt": text_prompt, "n": int(n)}
            if final_size:
                body["size"] = final_size
            skipped: list[str] = []
            if quality != "auto":
                if slim or extra_lean:
                    skipped.append("quality")
                else:
                    body["quality"] = quality
            if int(seed) >= 0:
                if slim or extra_lean:
                    skipped.append("seed")
                else:
                    body["seed"] = int(seed)
            if (negative_prompt or "").strip():
                if slim or extra_lean:
                    skipped.append("negative_prompt")
                else:
                    body["negative_prompt"] = negative_prompt.strip()
            if transparent:
                # OpenAI 的 gpt-image 系列靠这两个字段出透明底；不支持的模型会忽略或报错
                body["background"] = "transparent"
                body["output_format"] = "png"
            return body, skipped

        batch = None if image is None else (image.unsqueeze(0) if image.ndim == 3 else image)
        path = (endpoint or "").strip() or ("/images/generations" if batch is None else "/images/edits")
        url = api_config.url(path)

        files = []
        uris: list[str] = []
        if batch is not None:
            field = "image" if batch.shape[0] == 1 else "image[]"
            for i in range(batch.shape[0]):
                buf = io.BytesIO()
                tensor_to_pil(batch[i]).save(buf, format="PNG")
                files.append((field, (f"input_{i}.png", buf.getvalue(), "image/png")))

        def json_send(form: dict[str, Any], data_uris: list[str]):
            """JSON + base64 提交参考图；多图优先用 image 数组，不认再退回双字段。"""

            def call(shape: str):
                return _guard(
                    lambda: request_json(
                        session, api_config, "POST", url, _json_image_payload(attach_markup(form), data_uris, shape)
                    )
                )

            if len(data_uris) <= 1:
                return call("array")
            try:
                return call("array")
            except APIError as exc:
                if exc.status != 400 or not _is_param_error(exc):
                    raise
                log(f"该网关不认 image 数组（{str(exc)[:100]}），改用 image + images 双字段重试")
                return call("split")

        def send(body: dict[str, Any], lean: bool = False):
            if batch is None:
                payload = attach_markup(body)
                if response_format != "auto" and not lean:
                    payload["response_format"] = response_format
                if not lean:
                    merge_json_override(payload, extra_body)
                return _guard(lambda: request_json(session, api_config, "POST", url, payload))

            form = dict(body)
            if response_format != "auto" and not lean:
                form["response_format"] = response_format
            if not lean and (extra_body or "").strip() not in ("", "{}"):
                merge_json_override(form, extra_body)  # multipart 里数值会被转成字符串
            data_uris = uris or image_batch_to_data_uris(batch)

            if markup_state["on"]:
                # markup 只能走 JSON（multipart 没有放 base64 字段的地方）
                log("带版式标记图，直接走 JSON + base64")
                return json_send(form, data_uris)

            if prefers_json_upload(api_config.base_url):
                # 这个网关之前已经确认不收 multipart，直接走能成功的形态
                log("该网关已记录为不收 multipart，直接走 JSON + base64")
                return json_send(form, data_uris)
            try:
                return _guard(lambda: request_multipart(session, api_config, "POST", url, form, files))
            except APIError as exc:
                # 有些统一网关只收 JSON（把 multipart 的二进制当文本解析，报
                # "Request body must be valid UTF-8"），这里自动退回 base64 data URI
                if exc.status not in (400, 415, 422):
                    raise
                log(f"网关不接受 multipart（{exc.status}），改用 JSON + base64 重试")
                resp = json_send(form, data_uris)
                if remember_json_upload(api_config.base_url):
                    log("已记住该网关只收 JSON，后续图生图不再尝试 multipart")
                return resp

        common, skipped = build_common()
        if skipped:
            log(f"该模型不收 {', '.join(skipped)}，已跳过（其余参数照常发送）")
        if not is_rh(api_config):
            log(
                f"{'文生图' if batch is None else '图生图'} → {url} | "
                f"model={model_name} size={final_size or 'auto'} n={n}"
            )
            # 非默认附加字段单独打一行：400 时能立刻看出是哪个字段惹的（如 seedream 不吃 quality）
            extras = [key for key in common if key not in ("model", "prompt", "size", "n")]
            if extras:
                log(f"附加字段：{', '.join(extras)}")

        # v2.21.0：配置来自「RH 配置」时走 RunningHub 的任务式接口
        # （提交 → 轮询 → 拿 results[].url），下面那套 OpenAI 兼容流程整段跳过
        if is_rh(api_config):
            blobs, urls = self._rh_images(
                session,
                api_config,
                text_prompt,
                batch,
                model_name,
                bound_ratio if bound_ratio in ASPECT_RATIOS else str(size).strip(),
                float(resolution),
                final_size,
                bool(transparent),
                int(n),
                extra_body,
                markup_on=bool(markup_state["on"]),
            )
            resp = {}
        else:
            try:
                resp = send(common)
            except APIError as exc:
                if exc.status != 400 or not _is_param_error(exc):
                    raise
                if markup_state["on"]:
                    # 网关不认 markup：摘掉标记图先重试，保住图本身
                    markup_state["on"] = False
                    log(f"网关不认 markup 字段（{str(exc)[:120]}），去掉标记图重试一次")
                    resp = send(common)
                else:
                    if is_slim_model(model_name):
                        raise
                    # 网关说某个参数这个模型不认：把 quality / seed / negative_prompt 全去掉再试一次
                    log(f"网关拒绝部分参数（{exc.status}）：{str(exc)[:160]}")
                    lean_body, _ = build_common(extra_lean=True)
                    log("改用精简参数（只留 model / prompt / n / size）重试一次")
                    resp = send(lean_body, lean=True)
                    if remember_slim_model(model_name):
                        log(f"已记住 {model_name} 只吃精简参数，下次直接精简发送")

            # 有的模型（如 doubao-seedream-5-5）在网关上是异步任务：先回 {id, status, poll_url}，
            # 图要等 /tasks/{id} 变成 completed 才给。这里统一等它出结果再往下走。
            resp = self._await_task(resp, session, api_config)

            blobs, urls = self._collect(resp, session, api_config)
        if not blobs:
            raise RuntimeError(f"没有从响应中取到图片：{extract_error(resp)}")

        usage_text = usage_line(resp.get("usage") if isinstance(resp, dict) else None, "图像")
        if usage_text:
            log(usage_text)

        tensors = []
        masks: list[Any] = []
        for blob in blobs:
            tensor, alpha = bytes_to_tensor_with_mask(blob)
            tensors.append(tensor)
            masks.append(alpha)
        # 尺寸可能不一致，统一到第一张的尺寸以免 cat 失败
        h, w = tensors[0].shape[1], tensors[0].shape[2]
        fixed = []
        for t in tensors:
            if t.shape[1] != h or t.shape[2] != w:
                t = torch.nn.functional.interpolate(t.permute(0, 3, 1, 2), size=(h, w), mode="bilinear", antialias=True).permute(0, 2, 3, 1)
            fixed.append(t)
        out = torch.cat(fixed, dim=0)

        # 透明蒙版：有 alpha 就用 alpha，没有就填全不透明
        normalized_masks = []
        for i in range(out.shape[0]):
            mask = masks[i] if i < len(masks) else None
            if mask is None:
                normalized_masks.append(torch.ones((h, w)))
            elif tuple(mask.shape) != (h, w):
                normalized_masks.append(
                    torch.nn.functional.interpolate(
                        mask.unsqueeze(0).unsqueeze(0), size=(h, w), mode="bilinear", antialias=True
                    )[0, 0]
                )
            else:
                normalized_masks.append(mask)
        mask_out = torch.stack(normalized_masks, dim=0)
        has_alpha = float(mask_out.min()) < 0.999
        if transparent and not has_alpha:
            log("透明背景：这次没拿到透明通道（模型可能不支持 background=transparent），蒙版按全不透明输出")
        elif has_alpha:
            log(f"透明背景：已拿到透明通道（{int((mask_out < 0.999).sum().item())} 个透明像素）")

        info = "\n".join(urls) if urls else f"共 {len(blobs)} 张（base64 直返）"
        log(f"出图完成：{out.shape[0]} 张，{out.shape[2]}x{out.shape[1]}")
        # v2.17.0：跑通了就把模型名记进下拉，下次不用手打
        remember_model("image", model_name)
        ui = {"images": save_preview_ui(out)}
        return {"ui": ui, "result": (out, info, mask_out)}

    # ---------- v2.21.0：RunningHub 任务式接口 ----------
    def _rh_images(
        self,
        session,
        api_config,
        prompt,
        batch,
        model_name,
        ratio,
        resolution,
        final_size,
        transparent,
        n,
        extra_body,
        markup_on=False,
    ):
        """走 RunningHub：提交任务 → 轮询 → 下载 results[].url 里的图。"""
        # v2.26.0：一份 RH 配置可挂四类模型，先取「图像」那一套；生成节点的模型名优先
        cfg = resolve_for(api_config, "image", model_name)
        path = rh_path(cfg)
        if markup_on:
            log("RunningHub 的模型没有 markup 字段，版式标记图这次忽略；要控构图请用参考图 + 提示词")
        if ratio not in ASPECT_RATIOS:
            log(f"RunningHub 的模型只认标准比例，当前「{ratio}」按 1:1 发送")
            ratio = "1:1"

        refs = _public_urls(batch, "参考图")
        if refs:
            log(f"参考图已转公网地址 {len(refs)} 张（RunningHub 不收 base64）")

        tier = tier_of(resolution)
        body = image_body(
            path,
            prompt,
            ratio,
            tier,
            final_size or "1024x1024",
            refs,
            "transparent" if transparent else "",
        )
        merge_json_override(body, extra_body)
        log(
            f"RunningHub 生图：{model_name or path} | ratio={ratio} tier={tier} "
            f"size={final_size or '默认'} 参考图={len(refs)}"
        )

        blobs: list[bytes] = []
        urls: list[str] = []
        times = max(1, int(n or 1))
        if times > 1:
            log(f"提示：RunningHub 一次出一张，n={times} 会提交 {times} 次（按次计费）")
        for i in range(times):
            got = rh_run(session, cfg, path, body, expect="图像任务")
            picked = pick_urls(got["results"], "image")
            if not picked:
                raise RuntimeError(f"RunningHub 任务 {got['taskId']} 成功了但没挑出图片：{got['results']}")
            urls.extend(picked)
            for url in picked:
                blobs.append(download_bytes(session, cfg, url))
            if times > 1:
                log(f"第 {i + 1}/{times} 张完成（taskId {got['taskId']}）")
        return blobs, urls

    _IMAGE_KEY_RE = re.compile(r"^image(?:_(\d+))?$")

    @classmethod
    def _merge_reference_images(cls, image, kwargs):
        """把 image / image_2 / image_3 … 合并成一个 batch。

        未声明的动态接入点在 ComfyUI 里会以 kwargs 形式传到执行函数，
        所以这里按键名里的序号排序后拼接；尺寸不一致的按第一张缩放。
        """
        items: list[torch.Tensor] = []
        if torch.is_tensor(image):
            items.append(image)

        extras: list[tuple[int, torch.Tensor]] = []
        for key, value in (kwargs or {}).items():
            match = cls._IMAGE_KEY_RE.match(key or "")
            if match and torch.is_tensor(value):
                extras.append((int(match.group(1) or 1), value))
        extras.sort(key=lambda kv: kv[0])
        items.extend(v for _, v in extras)

        if not items:
            return None

        base = items[0] if items[0].ndim == 4 else items[0].unsqueeze(0)
        base = ensure_rgb(base)
        height, width = int(base.shape[1]), int(base.shape[2])

        merged: list[torch.Tensor] = []
        for tensor in items:
            t = tensor if tensor.ndim == 4 else tensor.unsqueeze(0)
            t = ensure_rgb(t)  # 宫格 / 排版合成的 RGBA 混进来时，通道不统一会 cat 失败
            if t.shape[1] != height or t.shape[2] != width:
                t = torch.nn.functional.interpolate(
                    t.permute(0, 3, 1, 2), size=(height, width), mode="bilinear", antialias=True
                ).permute(0, 2, 3, 1)
            merged.append(t)

        out = torch.cat(merged, dim=0)
        if len(items) > 1:
            log(f"合并 {len(items)} 路图像输入 → 共 {out.shape[0]} 张")
        return out

    # ------------------------------------------------------------------ 异步任务
    def _await_task(self, resp: Any, session, api_config, interval: int = 3, max_wait: int = 900):
        """响应是「已提交、待完成」的任务回执时，轮询到出图为止。

        方舟系的 doubao-seedream 在统一网关上是异步的：
        提交只回 ``{"id": "...", "status": "pending", "poll_url": "/unified/v1/tasks/<id>"}``，
        图片地址在 ``data[0].url``、用量在 ``usage.output.image_1_5k_count``。
        同步返回 data[] 的网关不受影响，直接原样返回。
        """
        if not isinstance(resp, dict):
            return resp
        if isinstance(resp.get("data"), list) and resp["data"]:
            return resp  # 已经拿到图了

        status = extract_status(resp)
        task_id = extract_task_id(resp)
        if not task_id or status not in ("pending", "running"):
            return resp  # 不是任务型响应，交给原来的解析逻辑

        query_url = api_config.url(_poll_path(resp, task_id))
        log(f"该模型走异步任务（{task_id}，状态 {status}），轮询 {query_url}")

        start = time.time()
        last_status = status
        next_beat = start + 30.0
        while True:
            try:
                import comfy.model_management as mm

                mm.throw_exception_if_processing_interrupted()
            except ImportError:
                pass

            time.sleep(max(1, interval))
            data = request_json(session, api_config, "GET", query_url)
            state = extract_status(data)
            if state != last_status:
                log(f"任务状态：{state}")
                last_status = state

            if state == "succeeded":
                if isinstance(data.get("data"), list) and data["data"]:
                    return data
                url = extract_url(data)
                if url:  # 少数网关只回一个地址
                    return {"data": [{"url": url}], "usage": data.get("usage")}
                raise RuntimeError(f"任务 {task_id} 已完成但没有返回图片：{extract_error(data)}")

            if state == "failed":
                raise RuntimeError(f"任务 {task_id} 失败：{extract_error(data)}")

            now = time.time()
            if now >= next_beat:
                log(f"已等待 {int(now - start)}s（状态 {state or 'unknown'}，上限 {max_wait}s）")
                next_beat = now + 30.0
            if now - start > max_wait:
                raise TimeoutError(
                    f"等待 {int(now - start)}s（上限 {max_wait}s）后图片任务 {task_id} 仍未完成，"
                    f"最后状态：{last_status or 'unknown'}。任务可能仍在网关侧执行，稍后重跑可能重复计费。"
                )

    def _collect(self, resp: Any, session, api_config):
        """把 data[] 里的 base64 / url 全部取出来转成二进制。"""
        blobs: list[bytes] = []
        urls: list[str] = []
        items = resp.get("data") if isinstance(resp, dict) else None
        if not isinstance(items, list) or not items:
            items = [resp]

        for item in items:
            if isinstance(item, dict):
                b64 = item.get("b64_json") or item.get("b64") or item.get("image_base64")
                if isinstance(b64, str) and b64:
                    if b64.startswith("data:"):
                        b64 = b64.split(",", 1)[-1]
                    blobs.append(_b64decode(b64))
                    continue
                url = item.get("url") or item.get("image_url")
                if isinstance(url, dict):
                    url = url.get("url")
                if isinstance(url, str) and url.startswith(("http://", "https://")):
                    blobs.append(download_bytes(session, api_config, url))
                    urls.append(url)
                    continue

        if not blobs:
            url = extract_url(resp)
            if url:
                blobs.append(download_bytes(session, api_config, url))
                urls.append(url)
        if not blobs:
            b64 = extract_b64(resp)
            if b64:
                blobs.append(_b64decode(b64))
        return blobs, urls


def _public_urls(batch, what="参考图") -> list[str]:
    """把 IMAGE 张量传成公网 URL：RunningHub 只认 http(s) 地址，data URI 会被任务阶段拒掉。"""
    if batch is None or not hasattr(batch, "shape") or int(batch.shape[0]) <= 0:
        return []
    from ..draftbench.cos import ensure_object

    out: list[str] = []
    for i in range(int(batch.shape[0])):
        buf = io.BytesIO()
        tensor_to_pil(batch[i]).save(buf, format="PNG")
        try:
            out.append(ensure_object(buf.getvalue(), ".png", "draftbench/rh-ref", content_type="image/png"))
        except Exception as exc:
            raise RuntimeError(
                f"{what}要公网地址才能交给 RunningHub（上游不收 base64），上传 COS 失败：{exc}\n"
                "两条路任选：① 在 ~/.draftbench/cos.json 配好桶名 / 地域 / 密钥，节点会自己传；"
                "② 先用「CaiZidong视觉工场 上传·媒体转地址」把图传成公网 URL 再走纯文字生图。"
            ) from exc
    return out


def _b64decode(text: str) -> bytes:
    import base64

    try:
        return base64.b64decode(text)
    except Exception as exc:
        raise APIError(f"图片 base64 解码失败：{exc}") from exc


def _json_image_payload(form: dict, uris: list[str], shape: str = "array") -> dict:
    """multipart 的回退形态：参考图以 base64 data URI 放进 JSON。

    单张用 `image`（字符串）；多张用 `image`（数组）——这是实测能过的形态。
    少数网关不认数组，会再退回 `image`（第一张）+ `images`（数组）双字段。
    字段名不合用时用 extra_body 覆盖同名键。
    """
    payload = dict(form)
    if not uris:
        return payload
    if len(uris) == 1:
        payload["image"] = uris[0]
    elif shape == "split":
        payload["image"] = uris[0]
        payload["images"] = list(uris)
    else:
        payload["image"] = list(uris)
    return payload


_PARAM_ERROR_HINTS = (
    "invalid or unsupported",
    "unsupported parameter",
    "unsupported param",
    "unknown parameter",
    "unrecognized",
    "not supported for this model",
    "extra fields not permitted",
    "invalid image parameters",   # 方舟 seedream：quality 之类不认时的原话
    "invalid_parameter",
    "invalid value",
)


def _poll_path(resp: Any, task_id: str) -> str:
    """把回执里的 poll_url 折成相对 base_url 的路径。

    网关给的是 `/unified/v1/tasks/<id>`，而 base_url 已经带到 `/unified/v1`，
    直接拼会变成 `/unified/v1/unified/v1/tasks/<id>`，所以从 `/tasks/` 起截。
    """
    raw = resp.get("poll_url") if isinstance(resp, dict) else None
    if isinstance(raw, str) and raw.strip():
        text = raw.strip()
        idx = text.find("/tasks/")
        if idx >= 0:
            return text[idx:]
        if text.startswith(("http://", "https://")):
            return text
        return text if text.startswith("/") else "/" + text
    return f"/tasks/{task_id}"


def _is_param_error(exc) -> bool:
    """判断 400 是不是「某个参数这个模型不认」，用来决定要不要精简参数重试。"""
    text = f"{exc} {getattr(exc, 'body', '')}".lower()
    if "utf-8" in text:  # 这是 multipart 编码问题，不是参数问题
        return False
    return any(hint in text for hint in _PARAM_ERROR_HINTS)


def _guard(call):
    """把上游的安全审核拒绝翻译成可操作的提示，其余异常原样抛出。"""
    try:
        return call()
    except APIError as exc:
        text = str(exc)
        low = text.lower()
        if "safety system" in low or "moderation" in low or "content policy" in low:
            raise RuntimeError(
                "上游安全审核拒绝了这次请求，通常由提示词或参考图内容触发。"
                "建议改用完整的自然语言句子（避免「1girl,」这类标签碎片），或换个模型重试。"
                f"原始信息：{text}"
            ) from exc
        raise


NODE_CLASS_MAPPINGS = {"DraftbenchImage": DraftbenchImageNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchImage": "CaiZidong视觉工场 图像生成"}