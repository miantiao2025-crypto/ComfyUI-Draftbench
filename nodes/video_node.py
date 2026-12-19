"""节点 4：调用视频模型生成视频（多图 / 多视频 / 多音频输入）。"""

from __future__ import annotations

import base64
import math
import os
import re
import time
from typing import Any

from ..draftbench.config import DEFAULT_VIDEO_MODEL, merge_json_override, pick_model, remember_model
from ..draftbench.cos import CosError, ensure_object
from ..draftbench.http_api import APIError, download_bytes, log, new_session, request_json
from ..draftbench.media import (
    audio_to_wav_bytes,
    image_batch_to_data_uris,
    make_video_output,
    sample_video_frames,
    save_bytes,
    save_preview_ui,
    video_to_bytes,
)
from ..draftbench.mentions import resolve_with_log
from ..draftbench.parsing import extract_error, extract_status, extract_task_id, extract_url
from ..draftbench.rh_client import is_rh, pick_urls, resolve_for, rh_path, run as rh_run, video_body
from ..draftbench.sizing import CUSTOM, RESOLUTION_SHORT_SIDE, ignored_custom, resolve_video_size
from ..draftbench.usage import usage_line

LAYOUT_CONTENT = "content 数组（方舟/即梦）"

# 本地视频 / 音频要不要自动传到 COS 换成公网 URL
AUTO_UPLOAD_AUTO = "自动（方舟系才传）"
AUTO_UPLOAD_ALWAYS = "总是上传"
AUTO_UPLOAD_NEVER = "不上传"
AUTO_UPLOAD_MODES = [AUTO_UPLOAD_AUTO, AUTO_UPLOAD_ALWAYS, AUTO_UPLOAD_NEVER]

# 模型名后缀决定了它接受哪一类素材：
#   -t2v 文生视频（不收任何素材）、-i2v 图生视频（首帧/尾帧）、-r2v 参考图生视频（reference_image）
# 方舟对不上号时不会忽略，而是直接 400 "Content does not match the selected model's video task"，
# 所以提交前先按后缀把素材归到对的位置。
_TASK_RE = re.compile(r"[-_](t2v|i2v|r2v)(?![a-z0-9])", re.I)


def _task_kind(model: str) -> str:
    match = _TASK_RE.search(model or "")
    return match.group(1).lower() if match else ""


# 网关把「这组参数没有对应后端」统一报成同一句英文，直接抛出去没人看得懂，先认出来再翻译。
_ROUTE_ERROR = "no verified route supports"

# 网关报「没有对应后端」时，按这个顺序逐个剔掉可选项再试。实测 MiniMax-H3-i2v：
#   fps / size（像素尺寸）会让路由匹配失败，ratio / duration / seconds / generate_audio 都正常。
# 这些都是「锦上添花」的字段，剔掉不影响出片；被拒的提交不建任务、不扣费，所以重试是安全的。
_DROPPABLE_FIELDS = ("fps", "size")

# 常见视频模型的分辨率上限（按模型名关键字匹配，值是短边像素）。表里没有的模型不猜，只按网关报错提示。
_MODEL_SHORT_SIDE_CAP: tuple[tuple[str, int], ...] = (
    ("minimax", 1080),
    ("seedance", 1080),
    ("sora", 1080),
    ("veo", 1080),
    ("kling", 1080),
    ("wan", 1080),
    ("hailuo", 1080),
    ("vidu", 1080),
)


def _short_side_cap(model: str) -> int:
    low = (model or "").lower()
    for key, cap in _MODEL_SHORT_SIDE_CAP:
        if key in low:
            return cap
    return 0


def _route_hint(model: str, size: str, size_px: str, duration: Any, aspect: str, api_style: str) -> str:
    """网关 400（参数没有对应后端）翻成人话，并说清这次到底发了什么、能怎么改。"""
    cap = _short_side_cap(model)
    lines = [
        "网关拒收这组视频参数（HTTP 400：No verified route supports the requested video parameters）。",
        f"这次提交的是：模型 {model or '（空）'} · 清晰度 {size} "
        f"{'→ ' + size_px if size_px else '（不发送尺寸）'} · 时长 {duration}s · 宽高比 {aspect}"
        f" · 协议 {api_style}。",
        "这句的意思是「按这套参数在网关里找不到任何已验证的后端」，不是节点算错了。"
        "常见原因是模型本身不认这个分辨率、时长组合，或者不认「帧率 / 像素尺寸」这类附加字段"
        "（fps、size 已经自动去掉各试过一遍，仍不通才会走到这里）。",
    ]
    if cap:
        lines.append(f"{model} 这类模型一般最高到 {cap}p（短边 {cap}），2k 及以上的档位通常只有图像侧支持。")
    lines.append("可以任选一种改法：")
    lines.append("① 把「视频清晰度」降到 1080p / 720p 再跑——视频要 2k 的话得换一个明确支持高分辨率的模型；")
    lines.append("② 换模型：视频节点上的「模型名」填了就以它为准，优先级高于配置节点的「视频模型」；")
    lines.append("③ 时长先改成 5s 这类标准值试通，再往上加；方舟 / 即梦系列记得把「协议适配」切到「方舟 Seedance」。")
    lines.append("提示：不少视频模型只认「宽高比」（ratio），不认像素尺寸（size）和帧率（fps）——"
                 "选这类模型时分辨率由模型自己定，节点发的 1920x1080 会被直接剔掉。")
    return "\n".join(lines)


class DraftbenchVideoNode:
    """视频生成。三种交互风格覆盖绝大多数中转站：

    - openai_sora : POST /videos/generations → 轮询状态 → GET /{id}/content 取文件
    - task_poll   : 提交拿 task_id，按 query_path 轮询，成功响应里带地址
    - sync        : 一次请求直接返回地址（快但易超时）

    媒体输入是多路动态接入的：接一个自动长出下一个。
    图像走 image / image_2 / image_3…，另有独立的 first_frame / last_frame；
    视频走 video / video_2…，音频走 audio / audio_2…。
    """

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "generate"
    RETURN_TYPES = ("VIDEO", "STRING")
    RETURN_NAMES = ("视频", "文件路径")
    DESCRIPTION = "调用视频模型生成视频，支持多图（含首尾帧）、多视频、多音频输入。"

    @classmethod
    def INPUT_TYPES(cls):
        # 控件顺序已冻结：新增参数一律追加到 optional 末尾，否则旧工作流会错位。
        # 输入接点（socket）不参与序列化，可以插在同类之间。
        return {
            "required": {
                "api_config": ("API_CONFIG",),
                "prompt": ("STRING", {"default": "", "multiline": True, "dynamicPrompts": True}),
                "model": ("STRING", {"default": "", "multiline": False, "tooltip": "留空 = 用配置节点上选的「视频模型」；这里填了就以这里为准（如 doubao-seedance-2-5-flash-261115-r2v / sora-2）"}),
            },
            "optional": {
                # ---- 媒体输入（多路动态） ----
                "image": ("IMAGE", {"tooltip": "参考图；只接一张时按首帧处理，接多张时按参考图处理"}),
                "first_frame": ("IMAGE", {"tooltip": "首帧图像（可选）"}),
                "last_frame": ("IMAGE", {"tooltip": "尾帧图像（可选）"}),
                "video": ("VIDEO", {"tooltip": "参考视频，可接多个"}),
                "video_path": ("STRING", {"default": "", "multiline": False, "tooltip": "参考视频文件路径，VIDEO 接口没接时用它"}),
                "audio": ("AUDIO", {"tooltip": "参考音频 / 配乐，可接多个"}),
                # ---- 生成参数 ----
                "duration": ("INT", {"default": 5, "min": -1, "max": 120, "step": 1, "tooltip": "输出时长（秒）。填 -1 = 跟随参考视频（视频编辑类任务只认 -1）"}),
                "size": (["480p", "720p", "1080p", "2k", "4k"], {"default": "720p", "tooltip": "分辨率档位，按短边换算（2k = 短边 1440）"}),
                "fps": ("INT", {"default": 24, "min": 0, "max": 60, "step": 1, "tooltip": "0 表示不发送该字段"}),
                "seed": ("INT", {"default": -1, "min": -1, "max": 2**31 - 1}),
                # ---- 协议适配 ----
                "api_style": (["openai_sora", "task_poll", "sync"], {"default": "openai_sora", "tooltip": "按你的网关文档选择"}),
                "payload_mode": (["完整参数", "仅 model+prompt", "方舟 Seedance"], {"default": "完整参数", "tooltip": "方舟/即梦系列选「方舟 Seedance」，参数会换成 ratio + resolution"}),
                "media_mode": (["嵌入请求体", "忽略媒体"], {"default": "嵌入请求体", "tooltip": "网关不认 base64 字段时选忽略，改用 extra_body 传 URL"}),
                "submit_path": ("STRING", {"default": "", "multiline": False, "tooltip": "留空按 api_style 取默认值"}),
                "query_path": ("STRING", {"default": "", "multiline": False, "tooltip": "支持 {task_id} 占位符"}),
                "content_path": ("STRING", {"default": "", "multiline": False, "tooltip": "仅 openai_sora 用，留空为默认"}),
                "poll_interval": ("INT", {"default": 5, "min": 1, "max": 60, "step": 1}),
                "max_wait": ("INT", {"default": 1800, "min": 30, "max": 7200, "step": 30, "tooltip": "最长等待秒数"}),
                "extra_body": ("STRING", {"default": "{}", "multiline": True}),
                "filename_prefix": ("STRING", {"default": "api_video/video", "multiline": False, "tooltip": "保存到 output 下的相对路径"}),
                "advanced": ("BOOLEAN", {
                    "default": False,
                    "label_on": "高级参数 开",
                    "label_off": "高级参数 关",
                    "tooltip": "打开后显示协议适配、轮询间隔、超时、extra_body",
                }),
                # ---- 以下为 v1.3 追加，只能放在末尾 ----
                "aspect": (["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "9:21", "自定义"], {
                    "default": "16:9",
                    "tooltip": "与图像节点一致；想在「自定义」时定像素，用底部的「自定义宽 / 自定义高」",
                }),
                "generate_audio": ("BOOLEAN", {
                    "default": True,
                    "label_on": "生成音频 开",
                    "label_off": "生成音频 关",
                    "tooltip": "是否让模型同时生成配音 / 音效",
                }),
                "media_layout": ([LAYOUT_CONTENT, "平铺字段（image / video / audio）"], {
                    "default": LAYOUT_CONTENT,
                    "tooltip": "方舟 / 即梦系列用 content 数组；OpenAI 风格网关用平铺字段",
                }),
                # ---- 以下为 v1.4.1 追加：公网素材地址（方舟只收 URL，不收 base64） ----
                "video_urls": ("STRING", {
                    "default": "",
                    "multiline": True,
                    "tooltip": "每行一个公网视频地址，按 @视频1、@视频2 顺序；填了就替代接点里的本地视频",
                }),
                "audio_urls": ("STRING", {
                    "default": "",
                    "multiline": True,
                    "tooltip": "每行一个公网音频地址，按 @音频1、@音频2 顺序；填了就替代接点里的本地音频",
                }),
                # ---- 以下为 v1.5.6 追加：自定义尺寸改成宽 / 高分开填 ----
                "custom_width": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 7680,
                    "step": 8,
                    "tooltip": "自定义宽度（像素）。只有宽高比选「自定义」时才生效；0 表示不用",
                }),
                "custom_height": ("INT", {
                    "default": 0,
                    "min": 0,
                    "max": 7680,
                    "step": 8,
                    "tooltip": "自定义高度（像素）。只有宽高比选「自定义」时才生效；0 表示不用",
                }),
                # ---- 以下为 v1.6.1 追加：接管已提交过的任务，不重复提交 ----
                "resume_task_id": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "已有任务 ID：填了就不再提交，直接轮询并下载这个任务的结果（超时 / 卡住后用）",
                }),
                # ---- 以下为 v2.8.1 追加：本地视频 / 音频自动传到 COS，换成公网 URL ----
                "auto_upload": (AUTO_UPLOAD_MODES, {
                    "default": AUTO_UPLOAD_AUTO,
                    "tooltip": "接点里接的是本地视频 / 音频、模型又只收公网 URL 时，自动传到 COS 再拿地址（密钥读 ~/.draftbench/cos.json）",
                }),
                # ---- 以下为 v2.14.0 追加：接「CaiZidong视觉工场 画幅」，比例与清晰度跟着它走 ----
                "aspect_in": ("STRING", {
                    "forceInput": True,
                    "tooltip": "接「CaiZidong视觉工场 画幅」或「CaiZidong视觉工场 版式框」的「宽高比」输出（如 9:16）：接上后「宽高比」下拉被忽略并收起",
                }),
                "size_in": ("STRING", {
                    "forceInput": True,
                    "tooltip": "接「CaiZidong视觉工场 画幅」的「视频清晰度」输出（480p / 720p / 1080p / 2k / 4k）：接上后「分辨率」下拉被忽略并收起",
                }),
            },
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return math.nan

    # ------------------------------------------------------------------ 主流程
    def generate(
        self,
        api_config,
        prompt,
        model,
        image=None,
        first_frame=None,
        last_frame=None,
        video=None,
        video_path="",
        audio=None,
        duration=5,
        size="720p",
        custom_size="",  # v1.5.7 起控件已移除，保留形参只为兼容旧请求
        fps=24,
        seed=-1,
        api_style="openai_sora",
        payload_mode="完整参数",
        media_mode="嵌入请求体",
        submit_path="",
        query_path="",
        content_path="",
        poll_interval=5,
        max_wait=900,
        extra_body="{}",
        filename_prefix="api_video/video",
        advanced=False,
        aspect="16:9",
        generate_audio=True,
        media_layout=LAYOUT_CONTENT,
        video_urls="",
        audio_urls="",
        custom_width=0,
        custom_height=0,
        resume_task_id="",
        auto_upload=AUTO_UPLOAD_AUTO,
        aspect_in="",
        size_in="",
        **kwargs,  # 动态接出来的 image_2 / video_2 / audio_2 … 都从这里进来
    ):
        # v2.16.0：生成节点填了模型就以它为准；留空才取配置节点上的视频模型
        model = pick_model(api_config, "video", model, DEFAULT_VIDEO_MODEL, log)

        # v2.14.0：接了「CaiZidong视觉工场 画幅」就以它为准，面板上的宽高比 / 分辨率不再参与
        bound_aspect = str(aspect_in or "").strip()
        if bound_aspect:
            if bound_aspect in ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "9:21", CUSTOM):
                if bound_aspect != str(aspect).strip():
                    log(f"宽高比跟随画幅节点：{bound_aspect}（面板上的「{aspect}」已忽略）")
                aspect = bound_aspect
            else:
                log(f"宽高比接入值「{bound_aspect}」认不出，仍按面板设置 {aspect}")
        bound_size = str(size_in or "").strip()
        if bound_size:
            if bound_size in ("480p", "720p", "1080p", "2k", "4k"):
                if bound_size != str(size).strip():
                    log(f"清晰度跟随画幅节点：{bound_size}（面板上的「{size}」已忽略）")
                size = bound_size
            else:
                log(f"清晰度接入值「{bound_size}」认不出，仍按面板设置 {size}")

        text_prompt = (prompt or "").strip()
        session = new_session(api_config)
        resume = (resume_task_id or "").strip()
        if resume and is_rh(api_config):
            log("RunningHub 的任务号不能填在「续跑任务号」里接续，这次按新任务提交（会重新计费）")
            resume = ""

        # 续跑模式：跳过提交，直接接管一个已经存在的任务（超时 / 卡住后白捡结果，不重复扣费）
        if resume:
            log(f"续跑模式：跳过提交，直接接管任务 {resume}（不会再次扣费）")
            data = self._poll_and_fetch(
                session, api_config, resume, api_style, query_path, content_path,
                int(poll_interval), int(max_wait),
            )
        else:
            if not text_prompt:
                raise ValueError(
                    "prompt 不能为空：视频节点的「提示词」框是空的。\n"
                    "两种填法任选：① 直接在框里打字；② 右键这个框 →「将控件转为输入」"
                    "（Convert widget to input），把「CaiZidong视觉工场 提示词」的 prompt 输出接过来。\n"
                    "只接了参考视频也要写一句，例如「按参考视频的画面和运镜生成」。"
                )
            data = self._submit_and_wait(
                session=session,
                api_config=api_config,
                text_prompt=text_prompt,
                model=model,
                kwargs=kwargs,
                image=image,
                first_frame=first_frame,
                last_frame=last_frame,
                video=video,
                video_path=video_path,
                audio=audio,
                duration=duration,
                size=size,
                custom_size=custom_size,
                aspect=aspect,
                fps=fps,
                seed=seed,
                generate_audio=generate_audio,
                api_style=api_style,
                payload_mode=payload_mode,
                media_mode=media_mode,
                media_layout=media_layout,
                submit_path=submit_path,
                query_path=query_path,
                content_path=content_path,
                poll_interval=poll_interval,
                max_wait=max_wait,
                extra_body=extra_body,
                video_urls=video_urls,
                audio_urls=audio_urls,
                custom_width=custom_width,
                custom_height=custom_height,
                auto_upload=auto_upload,
            )

        prefix = (filename_prefix or "api_video/video").strip()
        subdir, stem = os.path.split(prefix)
        path = save_bytes(data, prefix=stem or "video", subdir=subdir, ext=".mp4")
        log(f"视频已保存：{path}（{len(data) / 1024 / 1024:.2f} MB）")
        # v2.17.0：跑通了就把模型名记进下拉，下次不用手打
        remember_model("video", model)

        ui = {}
        try:
            frames, _ = sample_video_frames(path, max_frames=1, max_side=512, frame_cap=24)
            if frames:
                from ..draftbench.media import pil_to_tensor

                ui = {"images": save_preview_ui(pil_to_tensor(frames[0]))}
        except Exception as exc:
            log(f"封面帧预览生成失败（不影响结果）：{exc}")

        return {"ui": ui, "result": (make_video_output(path), path)}

    # ------------------------------------------------------------------ 提交并等待
    def _submit_and_wait(
        self, session, api_config, text_prompt, model, kwargs, image, first_frame,
        last_frame, video, video_path, audio, duration, size, custom_size, aspect,
        fps, seed, generate_audio, api_style, payload_mode, media_mode, media_layout,
        submit_path, query_path, content_path, poll_interval, max_wait, extra_body,
        video_urls, audio_urls, custom_width, custom_height, auto_upload=AUTO_UPLOAD_AUTO,
    ) -> bytes:
        # v2.21.0：配置来自「RH 配置」时走 RunningHub 的任务式接口
        if is_rh(api_config):
            return self._rh_video(
                session, api_config, text_prompt, model, kwargs, image, first_frame,
                last_frame, audio, duration, size, aspect, generate_audio,
                video_urls, audio_urls, poll_interval, max_wait, extra_body, media_mode,
            )
        payload = self._build_payload(
            model=model,
            prompt=text_prompt,
            kwargs=kwargs,
            image=image,
            first_frame=first_frame,
            last_frame=last_frame,
            video=video,
            video_path=video_path,
            audio=audio,
            duration=duration,
            size=size,
            custom_size=custom_size,
            aspect=aspect,
            fps=fps,
            seed=seed,
            generate_audio=generate_audio,
            api_style=api_style,
            payload_mode=payload_mode,
            media_mode=media_mode,
            media_layout=media_layout,
            video_urls=video_urls,
            audio_urls=audio_urls,
            custom_width=custom_width,
            custom_height=custom_height,
            auto_upload=auto_upload,
        )
        merge_json_override(payload, extra_body)

        submit = (submit_path or "").strip() or "/videos/generations"
        submit_url = api_config.url(submit)

        # 提交前先把「模型大概率不认这个档位」点出来，省掉一次 400 往返和一次扣费风险
        cap = _short_side_cap(model)
        short = RESOLUTION_SHORT_SIDE.get(str(size).strip())
        if cap and short and short > cap:
            log(
                f"提示：{model} 这类模型一般最高到 {cap}p（短边 {cap}），这次选了 {size}"
                f"（短边 {short}），网关很可能会回「参数没有对应后端」；要求稳就先降到 {cap}p 试通"
            )

        def _run(body: dict[str, Any]) -> bytes:
            log(f"视频任务提交 → {submit_url} | model={body.get('model')} style={api_style}")
            resp = _post(session, api_config, submit_url, body)

            if api_style == "sync":
                url = extract_url(resp)
                if not url:
                    raise RuntimeError(f"同步模式未取到视频地址：{extract_error(resp)}")
                return download_bytes(session, api_config, url)

            task_id = extract_task_id(resp)
            if not task_id:
                # 少数网关提交即返回地址
                url = extract_url(resp)
                if url:
                    return download_bytes(session, api_config, url)
                raise RuntimeError(f"提交成功但没拿到 task_id：{extract_error(resp)}")

            return self._poll_and_fetch(
                session, api_config, task_id, api_style, query_path, content_path,
                int(poll_interval), int(max_wait),
            )

        initial_size = str(payload.get("size") or "")
        try:
            return _run(payload)
        except (RuntimeError, APIError) as exc:
            # 网关把「不认某个字段」也说成「没有对应后端」，所以先逐项剔掉可选的附加参数再试。
            # 被拒的提交不会建任务、不扣费，退出时抛原始错误即可。
            if _ROUTE_ERROR in str(exc).lower():
                for field in _DROPPABLE_FIELDS:
                    if field not in payload:
                        continue
                    log(
                        f"网关不认「{field}={payload[field]}」这组参数（回的仍是「没有对应后端」），"
                        f"去掉它重试一次（被拒的提交不扣费）"
                    )
                    payload.pop(field, None)
                    try:
                        return _run(payload)
                    except (RuntimeError, APIError) as retry_exc:
                        if _ROUTE_ERROR not in str(retry_exc).lower():
                            raise
                raise RuntimeError(
                    _route_hint(
                        model,
                        size,
                        str(initial_size or ""),
                        payload.get("duration", duration),
                        aspect,
                        api_style,
                    )
                ) from None
            # Seedance 会把「按参考视频改」这类提示词识别成视频编辑任务：此时时长必须跟随原视频
            # （duration 只认 -1），否则任务直接失败。失败重提不额外扣费，所以自动改一版再试。
            if not _needs_duration_lock(str(exc)) or payload.get("duration") in (-1, None):
                raise
            log("上游把任务识别成视频编辑：时长必须跟随参考视频，改成 duration=-1 重试一次")
            payload["duration"] = -1
            payload.pop("seconds", None)
            return _run(payload)

    # ------------------------------------------------------------------ 组装请求体
    # ---------- v2.21.0：RunningHub 任务式接口 ----------
    def _rh_video(
        self, session, api_config, prompt, model, kwargs, image, first_frame,
        last_frame, audio, duration, size, aspect, generate_audio,
        video_urls, audio_urls, poll_interval, max_wait, extra_body, media_mode,
    ) -> bytes:
        """走 RunningHub：提交任务 → 轮询 → 下载 results[].url 里的 mp4。"""
        # v2.26.0：一份 RH 配置可挂四类模型，先取「视频」那一套；生成节点的模型名优先
        cfg = resolve_for(api_config, "video", model)
        path = rh_path(cfg)
        low = path.lower()
        if "hailuo-h3" in low and str(size).lower() in ("480p", "1080p", "4k"):
            log("MiniMax-H3 只有 768P / 2K 两档，这次按最接近的发")
        if "happywan" in low and str(size).lower() in ("2k", "4k"):
            log("万相标准版最高 1080p，2K/4K 会按 1080p 提交")

        first_url = (_rh_upload([first_frame], "首帧", first_only=True) or [""])[0]
        last_url = (_rh_upload([last_frame], "尾帧", first_only=True) or [""])[0]
        ref_urls: list[str] = []
        for tensor in _collect(kwargs, "image", image):
            ref_urls.extend(_rh_upload([tensor], "参考图"))

        auds: list[str] = []
        if media_mode != "忽略媒体":
            auds = _split_urls(audio_urls, "音频URL")
            if not auds:
                wavs = [w for w in (audio_to_wav_bytes(a) for a in _collect(kwargs, "audio", audio)) if w]
                if wavs:
                    auds = _rh_upload(wavs, "音频", ext=".wav", mime="audio/wav")

        if (video_urls or "").strip():
            log("RunningHub 这几个视频模型不吃参考视频，「视频URL」这次不发送")

        body = video_body(
            path,
            prompt,
            size,
            aspect,
            int(duration or 5),
            first_frame=first_url,
            last_frame=last_url,
            image_urls=ref_urls,
            audio_urls=auds,
            generate_audio=bool(generate_audio),
        )
        merge_json_override(body, extra_body)
        log(
            f"RunningHub 视频：{model or path} | 首帧={'有' if first_url else '无'} "
            f"尾帧={'有' if last_url else '无'} 参考图={len(ref_urls)} 音频={len(auds)} "
            f"时长={body.get('duration')}s 档位={body.get('resolution')}"
        )
        got = rh_run(
            session, cfg, path, body,
            poll_interval=max(3, int(poll_interval or 5)),
            max_wait=max(300, int(max_wait or 900)),
            expect="视频任务",
        )
        picked = pick_urls(got["results"], "video") or got["urls"]
        log(f"RunningHub 视频完成（taskId {got['taskId']}，等了 {int(got['waited'])}s）")
        return download_bytes(session, cfg, picked[0], max_mb=2048.0)

    def _build_payload(
        self,
        model,
        prompt,
        kwargs,
        image,
        first_frame,
        last_frame,
        video,
        video_path,
        audio,
        duration,
        size,
        custom_size,
        aspect,
        fps,
        seed,
        generate_audio,
        api_style,
        payload_mode,
        media_mode,
        media_layout,
        video_urls="",
        audio_urls="",
        custom_width=0,
        custom_height=0,
        auto_upload=AUTO_UPLOAD_AUTO,
    ) -> dict[str, Any]:

        # ---------- 1) 收集多路媒体 ----------
        image_inputs = _collect(kwargs, "image", image)
        video_inputs = _collect(kwargs, "video", video)
        audio_inputs = _collect(kwargs, "audio", audio)

        image_uris: list[str] = []
        for tensor in image_inputs:
            image_uris.extend(image_batch_to_data_uris(tensor))

        frame_first = image_batch_to_data_uris(first_frame)[:1]
        frame_last = image_batch_to_data_uris(last_frame)[:1]

        # 公网地址优先：方舟系只认 URL，base64 会被任务阶段拒掉（reference_video must be provided as a web url）
        url_videos = _split_urls(video_urls, "视频URL")
        url_audios = _split_urls(audio_urls, "音频URL")

        local_video_uris: list[str] = []
        local_video_raw: list[bytes] = []
        for item in video_inputs:
            raw = video_to_bytes(item)
            if raw:
                local_video_raw.append(raw)
                local_video_uris.append(_data_uri(raw, "video/mp4"))
        single_path = (video_path or "").strip()
        if single_path:
            if _is_url(single_path):
                if single_path not in url_videos:
                    url_videos.insert(0, single_path)
            elif not local_video_uris:
                raw = video_to_bytes(None, single_path)
                if raw:
                    local_video_raw.append(raw)
                    local_video_uris.append(_data_uri(raw, "video/mp4"))

        local_audio_uris: list[str] = []
        local_audio_raw: list[bytes] = []
        for item in audio_inputs:
            wav = audio_to_wav_bytes(item)
            if wav:
                local_audio_raw.append(wav)
                local_audio_uris.append(_data_uri(wav, "audio/wav"))

        if url_videos:
            if local_video_uris:
                log(f"已填视频URL，接点里的 {len(local_video_uris)} 段本地视频不再发送")
            local_video_uris = []
        if url_audios:
            if local_audio_uris:
                log(f"已填音频URL，接点里的 {len(local_audio_uris)} 条本地音频不再发送")
            local_audio_uris = []

        # 本地素材 → 公网 URL：能自动传的时候先传，省得用户手动传一遍再贴进来
        uploaded_videos: list[str] = []
        uploaded_audios: list[str] = []
        if media_mode != "忽略媒体" and _should_auto_upload(auto_upload, model):
            if local_video_uris and local_video_raw:
                try:
                    uploaded_videos = _upload_local_media(local_video_raw, ".mp4", "视频")
                    local_video_uris = []
                except CosError as exc:
                    log(f"本地视频自动上传失败，继续按本地素材处理：{exc}")
            if local_audio_uris and local_audio_raw:
                try:
                    uploaded_audios = _upload_local_media(local_audio_raw, ".wav", "音频")
                    local_audio_uris = []
                except CosError as exc:
                    log(f"本地音频自动上传失败，继续按本地素材处理：{exc}")

        video_uris = list(url_videos) + uploaded_videos + list(local_video_uris)
        audio_uris = list(url_audios) + uploaded_audios + list(local_audio_uris)

        # 方舟系模型要求参考视频/音频是公网 URL，本地素材以 base64 提交必然在任务阶段失败，
        # 提交前就拦下来，别让它白跑一轮（也避免占用配额）。
        if (local_video_uris or local_audio_uris) and media_mode != "忽略媒体":
            if _is_ark_family(model):
                raise ValueError(
                    "该模型要求参考视频/音频是公网 URL，不能传 base64（上游原话："
                    "reference_video must be provided as a web url）。\n"
                    "两条路任选：① 把「本地素材自动上传」设成「自动（方舟系才传）」，并在 "
                    "~/.draftbench/cos.json 配好桶名 / 地域 / 密钥，节点会自己传；"
                    "② 手动传好后填进「视频URL」「音频URL」（一行一个，顺序即 @视频1、@视频2…）。"
                    "图像不受影响，仍可直接接图像接点。"
                )

        if media_mode != "忽略媒体":
            log(
                f"媒体入参：图 {len(image_uris)} 张（首帧 {len(frame_first)} / 尾帧 {len(frame_last)}）"
                f"，视频 {len(video_uris)} 段（URL {len(url_videos) + len(uploaded_videos)}"
                f"{'，其中自动上传 ' + str(len(uploaded_videos)) if uploaded_videos else ''}）"
                f"，音频 {len(audio_uris)} 条（URL {len(url_audios) + len(uploaded_audios)}"
                f"{'，其中自动上传 ' + str(len(uploaded_audios)) if uploaded_audios else ''}）"
            )

        # 提示词里的 @图N / @视频N / @音频N / @首帧 / @尾帧：按实际接入数量规范化并校验
        prompt = resolve_with_log(
            prompt,
            {
                "图": len(image_uris),
                "视频": len(video_uris),
                "音频": len(audio_uris),
                "首帧": 1 if frame_first else 0,
                "尾帧": 1 if frame_last else 0,
            },
            log,
        )

        # ---------- 2) 尺寸 ----------
        size_px = resolve_video_size(aspect, size, custom_size, custom_width, custom_height)
        ignored = ignored_custom(aspect, custom_width, custom_height, custom_size)
        if ignored:
            log(f"提示：{ignored}")
        elif str(aspect).strip() == CUSTOM:
            log(f"自定义尺寸：{int(custom_width)}x{int(custom_height)} → {size_px or '不发送'}")

        # ---------- 3) 生成参数 ----------
        payload: dict[str, Any] = {"model": (model or "").strip()}

        if media_layout != LAYOUT_CONTENT:
            payload["prompt"] = prompt

        if payload_mode == "完整参数":
            if size_px:
                payload["size"] = size_px
            # 方舟 / 即梦系只认 ratio，只发像素尺寸会被静默忽略，
            # 结果要么退回默认比例，要么跟随参考图比例。
            if aspect != CUSTOM and str(aspect).strip().lower() not in ("", "auto"):
                payload["ratio"] = str(aspect).strip()
            # 方舟 / 即梦 / 可灵系认 duration，OpenAI Sora 认 seconds。
            # 统一网关常按模型名转发到不同后端，所以两种都发，谁认哪个用哪个。
            payload["duration"] = int(duration)
            if api_style == "openai_sora" and int(duration) > 0:
                payload["seconds"] = int(duration)
            if int(fps) > 0:
                payload["fps"] = int(fps)
            if int(seed) >= 0:
                payload["seed"] = int(seed)
            payload["generate_audio"] = bool(generate_audio)
            log(f"尺寸：宽高比 {aspect} + {size} → {size_px or '不发送'}；时长 {int(duration)}s")

        elif payload_mode == "方舟 Seedance":
            payload["duration"] = int(duration)
            payload["resolution"] = str(size).strip()
            if aspect == CUSTOM:
                log("方舟协议不支持自定义像素，已按 ratio=adaptive 提交")
            elif str(aspect).lower() != "auto":
                payload["ratio"] = str(aspect).strip()
            payload["generate_audio"] = bool(generate_audio)
            log(f"方舟参数：ratio={payload.get('ratio', 'adaptive')} resolution={payload['resolution']}")

        # ---------- 4) 媒体 ----------
        if media_mode == "忽略媒体":
            return payload

        kind = _task_kind(model)
        if kind:
            log(f"模型任务类型：{kind}（按后缀分配素材角色）")

        if media_layout == LAYOUT_CONTENT:
            payload["content"] = _content_items(
                prompt, image_uris, frame_first, frame_last, video_uris, audio_uris, kind
            )
        else:
            _flat_media(payload, image_uris, frame_first, frame_last, video_uris, audio_uris)

        return payload

    # ------------------------------------------------------------------ 轮询
    def _poll_and_fetch(
        self, session, api_config, task_id: str, api_style: str,
        query_path: str, content_path: str, interval: int, max_wait: int,
    ) -> bytes:
        default_query = "/videos/generations/{task_id}"
        query = (query_path or "").strip() or default_query
        query_url = api_config.url(query.replace("{task_id}", task_id))
        content = (content_path or "").strip() or "/videos/generations/{task_id}/content"
        content_url = api_config.url(content.replace("{task_id}", task_id))

        log(f"任务 {task_id} 已提交，开始轮询 {query_url}")
        start = time.time()
        deadline = start + max_wait
        last_status = ""
        next_beat = start + 30.0
        while True:
            try:
                import comfy.model_management as mm

                mm.throw_exception_if_processing_interrupted()
            except ImportError:
                pass

            time.sleep(max(1, interval))
            resp = request_json(session, api_config, "GET", query_url)
            status = extract_status(resp)
            if status != last_status:
                log(f"任务状态：{status}")
                last_status = status

            if status == "succeeded":
                usage_text = usage_line(resp.get("usage") if isinstance(resp, dict) else None, "视频")
                if usage_text:
                    log(usage_text)
                url = extract_url(resp)
                if url:
                    return download_bytes(session, api_config, url)
                if api_style == "openai_sora":
                    log(f"状态完成但无地址，改走 content 端点：{content_url}")
                    return download_bytes(session, api_config, content_url)
                raise RuntimeError(f"任务已完成但没有返回视频地址：{extract_error(resp)}")

            if status == "failed":
                raise RuntimeError(f"任务 {task_id} 失败：{_translate(extract_error(resp))}")

            # 有的网关不返回 status 字段，只有地址；出现地址即视为完成
            url = extract_url(resp)
            if url and status == "unknown":
                log("响应中已出现视频地址，视为完成")
                return download_bytes(session, api_config, url)

            # 每 30 秒报一次心跳：以前只在状态变化时打日志，卡住时会静默十几分钟，看着像假死
            now = time.time()
            if now >= next_beat:
                log(f"已等待 {int(now - start)}s（状态 {status or 'unknown'}，上限 {max_wait}s）")
                next_beat = now + 30.0

            if now > deadline:
                raise TimeoutError(_timeout_hint(task_id, int(now - start), last_status, max_wait))


# ---------------------------------------------------------------------- 工具

_STRIP_HINTS = (
    "unsupported param",
    "unsupported parameter",
    "unexpected keyword",
    "extra fields not permitted",
    "not support",
    "does not support",
    "invalid request",
)
_SLIM_KEYS = ("model", "prompt", "content")


def _post(session, api_config, url, payload):
    """参数兼容性兜底：网关嫌字段太多时，退化成 model/prompt/content 再试一次。"""
    try:
        return request_json(session, api_config, "POST", url, payload)
    except APIError as exc:
        low = str(exc).lower()
        if "web url" in low:
            raise APIError(_translate(str(exc)), exc.status, getattr(exc, "body", "")) from exc
        if "does not match the selected model" in low:
            kind = _task_kind(payload.get("model"))
            raise APIError(
                "模型不收这次提交的素材类型（方舟原话：Content does not match the selected model's video task）。"
                f"当前模型 {payload.get('model')} 的后缀是 {kind or '未知'}："
                "-t2v 只收文本、-i2v 收首帧/尾帧、-r2v 收参考图。"
                "换成后缀匹配的模型，或把素材接到对应的接点上。",
                exc.status,
                getattr(exc, "body", ""),
            ) from exc
        if exc.status == 400 and any(h in low for h in _STRIP_HINTS):
            slim = {k: v for k, v in payload.items() if k in _SLIM_KEYS}
            if len(slim) != len(payload):
                log("网关不认这些参数，去掉生成参数后重试一次（保留 model/prompt/content）")
                return request_json(session, api_config, "POST", url, slim)
        raise


def _collect(kwargs: dict, prefix: str, base) -> list:
    """把 base 参数与 kwargs 里的 prefix_N 一起按序号收集。"""
    merged: dict[str, Any] = {k: v for k, v in kwargs.items() if v is not None}
    if base is not None:
        merged[prefix] = base

    pattern = re.compile(rf"^{prefix}(?:_(\d+))?$")
    found: list[tuple[int, Any]] = []
    for key, value in merged.items():
        match = pattern.match(key)
        if not match or value is None:
            continue
        index = int(match.group(1)) if match.group(1) else 1
        found.append((index, value))
    found.sort(key=lambda pair: pair[0])
    return [value for _, value in found]


def _content_items(
    prompt, image_uris, frame_first, frame_last, video_uris, audio_uris, kind=""
) -> list[dict]:
    """方舟 / 即梦的 content 数组格式。

    角色按模型后缀分配，否则方舟会以「Content does not match the selected model's video task」拒绝：

    - r2v（参考图生视频）：所有图都按 reference_image 提交，首帧/尾帧接点也归到参考图
    - i2v（图生视频）：图按 first_frame / last_frame 提交，超过 2 张的部分忽略并提示
    - t2v（文生视频）：不接收任何素材，直接丢掉并提示
    - 后缀未知：沿用老习惯——单图当首帧，多图当参考图
    """
    items: list[dict] = [{"type": "text", "text": prompt}]

    def add_image(uri: str, role: str) -> None:
        items.append({"type": "image_url", "image_url": {"url": uri}, "role": role})

    tail_media = []
    if kind != "t2v":
        for uri in video_uris:
            tail_media.append({"type": "video_url", "video_url": {"url": uri}, "role": "reference_video"})
        for uri in audio_uris:
            tail_media.append({"type": "audio_url", "audio_url": {"url": uri}, "role": "reference_audio"})

    if kind == "r2v":
        refs = list(frame_first)
        refs += list(image_uris)
        refs += list(frame_last)
        if frame_first or frame_last:
            log("该模型是参考图生视频（-r2v），首帧/尾帧已按参考图提交")
        for uri in refs:
            add_image(uri, "reference_image")
        items.extend(tail_media)
        return items

    if kind == "i2v":
        ordered = list(frame_first) + list(image_uris) + list(frame_last)
        for uri in ordered[:1]:
            add_image(uri, "first_frame")
        for uri in ordered[1:2]:
            add_image(uri, "last_frame")
        if len(ordered) > 2:
            log(f"该模型是图生视频（-i2v），只收首帧和尾帧，多出的 {len(ordered) - 2} 张已忽略")
        items.extend(tail_media)
        return items

    if kind == "t2v" and (image_uris or frame_first or frame_last or video_uris or audio_uris):
        log("该模型是文生视频（-t2v），不接收素材，已忽略本次接入的图/视频/音频")
        return items

    for uri in frame_first:
        add_image(uri, "first_frame")

    if image_uris:
        if len(image_uris) == 1 and not frame_first:
            add_image(image_uris[0], "first_frame")
        else:
            for uri in image_uris:
                add_image(uri, "reference_image")

    for uri in frame_last:
        add_image(uri, "last_frame")

    items.extend(tail_media)
    return items


def _flat_media(payload, image_uris, frame_first, frame_last, video_uris, audio_uris) -> None:
    """OpenAI 风格：单个用单数字段，多个用复数字段（同时保留第一个以兼容只认单数的网关）。"""
    if frame_first:
        payload["first_frame"] = frame_first[0]
    if frame_last:
        payload["last_frame"] = frame_last[0]

    if image_uris:
        payload["image"] = image_uris[0]
        if len(image_uris) > 1:
            payload["images"] = image_uris
    if video_uris:
        payload["video"] = video_uris[0]
        if len(video_uris) > 1:
            payload["videos"] = video_uris
    if audio_uris:
        payload["audio"] = audio_uris[0]
        if len(audio_uris) > 1:
            payload["audios"] = audio_uris


def _data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _is_url(value: str) -> bool:
    return (value or "").strip().lower().startswith(("http://", "https://"))


def _split_urls(text: str, label: str) -> list[str]:
    """一行一个公网地址，允许逗号分隔；非 http(s) 的条目跳过并提示。"""
    urls: list[str] = []
    for chunk in re.split(r"[\s,，]+", text or ""):
        item = chunk.strip()
        if not item:
            continue
        if _is_url(item):
            if item not in urls:
                urls.append(item)
        else:
            log(f"{label} 里的「{item}」不是 http(s) 地址，已跳过")
    return urls


def _is_ark_family(model: str) -> bool:
    """方舟 / 即梦系模型：参考视频、参考音频只收公网 URL。"""
    name = (model or "").lower()
    if _task_kind(name) in ("r2v", "i2v"):
        return True
    return any(token in name for token in ("seedance", "doubao", "jimeng", "jimeng-", "ark-"))


def _needs_duration_lock(message: str) -> bool:
    """上游把任务判成视频编辑时，要求 duration=-1（跟随参考视频）。"""
    low = (message or "").lower()
    if "video editing" in low or "视频编辑" in low:
        return True
    return "duration" in low and "must be -1" in low.replace("`", "").replace("'", "")


def _should_auto_upload(mode: str, model: str) -> bool:
    """「自动」只在方舟系这种非 URL 不可的模型上开，「总是上传」不看模型。"""
    mode = (mode or AUTO_UPLOAD_AUTO).strip()
    if mode == AUTO_UPLOAD_NEVER:
        return False
    if mode == AUTO_UPLOAD_ALWAYS:
        return True
    return _is_ark_family(model)


def _upload_local_media(items: list[bytes], ext: str, label: str, folder: str = "draftbench/ref") -> list[str]:
    """把本地素材按内容哈希传到 COS，返回公网 URL；同一份字节复跑不会重复上传。"""
    urls: list[str] = []
    for index, data in enumerate(items, start=1):
        url = ensure_object(data, ext, folder)
        urls.append(url)
        log(f"{label}{index} 已上传（{len(data) / 1024 / 1024:.2f} MB）→ {url}")
    return urls


def _rh_upload(items: list, label: str, ext: str = ".png", mime: str = "image/png", first_only: bool = False) -> list[str]:
    """IMAGE / 音频张量 → 公网 URL：RunningHub 只认 http(s)，base64 会在任务阶段被拒。"""
    from ..draftbench.media import tensor_to_pil

    urls: list[str] = []
    for index, item in enumerate(items, start=1):
        if item is None:
            continue
        batch = 1
        try:
            if ext == ".wav":
                data = item
            else:
                tensor = item.unsqueeze(0) if item.ndim == 3 else item
                batch = int(tensor.shape[0])
                for frame in range(batch if not first_only else 1):
                    buf = __import__("io").BytesIO()
                    tensor_to_pil(tensor[frame]).save(buf, format="PNG")
                    url = ensure_object(buf.getvalue(), ext, "draftbench/rh-ref", content_type=mime)
                    urls.append(url)
                    log(f"{label}{index} 已上传 → {url}")
                continue
            url = ensure_object(data, ext, "draftbench/rh-ref", content_type=mime)
        except CosError as exc:
            raise ValueError(
                f"{label}要公网地址才能交给 RunningHub（上游不收 base64），上传 COS 失败：{exc}\n"
                "两条路任选：① 在 ~/.draftbench/cos.json 配好桶名 / 地域 / 密钥，节点会自己传；"
                "② 先把素材传到任意公开地址，再填「视频URL」「音频URL」或改用参考图 URL。"
            ) from exc
        urls.append(url)
        log(f"{label}{index} 已上传 → {url}")
    return urls


_URL_REQUIRED_HINT = (
    "上游要求参考视频/音频必须是公网 URL，不能是 base64。"
    "把素材上传到任意可公开访问的地址，填进「视频URL」「音频URL」后再运行。"
)


def _timeout_hint(task_id: str, waited: int, last_status: str, max_wait: int) -> str:
    return (
        f"等待 {waited}s（上限 {max_wait}s）后任务仍未完成。\n"
        f"任务 ID：{task_id}\n"
        f"最后状态：{last_status or 'unknown'}\n"
        "上游可能卡在排队或执行里。别直接重跑——那会重新提交、再扣一次费。\n"
        "打开节点「高级参数」，把上面的任务 ID 填进「续跑任务ID」，再运行一次："
        "这次不会提交新任务，只接管这个任务并下载结果。也可以稍后等网关那边跑完再续跑一次捡回来。"
    )


def _translate(msg: str) -> str:
    low = (msg or "").lower()
    if "web url" in low and ("reference_video" in low or "reference_audio" in low or "must be provided" in low):
        return f"{_URL_REQUIRED_HINT}原始信息：{msg}"
    return msg


NODE_CLASS_MAPPINGS = {"DraftbenchVideo": DraftbenchVideoNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchVideo": "CaiZidong视觉工场 视频生成"}