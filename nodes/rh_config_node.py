"""节点 13：CaiZidong视觉工场 RH 配置（RunningHub 模型内置清单）。"""

from __future__ import annotations

from ..draftbench.config import NO_KEY_NAME, ConfigError, build_config, find_key_entry, key_name_options
from ..draftbench.rh_presets import (
    KIND_LABELS,
    base_for,
    choice_options,
    resolve,
    template_json,
    text_site_warning,
)
from ..draftbench.rh_site import AUTO_SITE, SITE_CHOICES, detect_site, site_label, site_of_choice

# 四类下拉里的「不指定」：不动上面的内置模型
NO_PICK = "（不指定）"


class DraftbenchRHConfigNode:
    """把 RunningHub 上已经跑通的模型内置成一份清单：选一个模型，节点直接把
    接口地址、模型名、接口路径、请求体字段模板一起给出来，不用再手抄参数。
    """

    CATEGORY = "CaiZidong视觉工场"
    FUNCTION = "build"
    RETURN_TYPES = ("API_CONFIG", "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("接口配置", "模型名", "接口路径", "模型类型", "参数模板")
    DESCRIPTION = (
        "内置 RunningHub 的模型清单（.ai / .cn 两站通用）：选定模型即输出接口地址、模型名、"
        "接口路径与请求体模板；还能按文案 / 图像 / 音频 / 视频分别指定，一份配置喂四类节点；"
        "站点默认按密钥自动识别。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "rh_model": ("COMBO", {
                    "options": choice_options(),
                    "default": choice_options()[0],
                    "tooltip": "默认模型（图像 / 视频 / 音频 / 文本）：下面四类没单独指定时，就按这个走",
                }),
            },
            "optional": {
                "api_key": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "留空则读密钥文件。.ai 与 .cn 的密钥不通用，节点会按密钥自动识别站点",
                }),
                "timeout": ("INT", {"default": 120, "min": 5, "max": 1800, "step": 5,
                                    "tooltip": "单次请求超时（秒）；提交后是轮询，不会卡在这一步"}),
                "max_retries": ("INT", {"default": 2, "min": 0, "max": 10, "step": 1,
                                        "tooltip": "429 / 5xx / 网络抖动时的重试次数"}),
                "proxy": ("STRING", {"default": "", "multiline": False,
                                     "tooltip": "如 http://127.0.0.1:7892，留空为直连"}),
                "advanced": ("BOOLEAN", {
                    "default": False,
                    "label_on": "高级参数 开",
                    "label_off": "高级参数 关",
                    "tooltip": "打开后显示超时、重试、代理、密钥文件与模板开关",
                }),
                "api_key_file": ("STRING", {
                    "default": "",
                    "multiline": False,
                    "tooltip": "密钥文件路径；留空则依次找包目录 api_key.txt、ComfyUI 根 .draftbench_key、~/.draftbench/api_key",
                }),
                "key_name": ("COMBO", {
                    "options": key_name_options(),
                    "default": NO_KEY_NAME,
                    "tooltip": "从密钥文件里选一条配置（接口地址固定用 runninghub.ai，只借用它的密钥）",
                }),
                "show_template": ("BOOLEAN", {
                    "default": True,
                    "label_on": "参数模板 开",
                    "label_off": "参数模板 关",
                    "tooltip": "关掉后「参数模板」输出为空，只给模型名与接口路径",
                }),
                "site": ("COMBO", {
                    "options": SITE_CHOICES,
                    "default": AUTO_SITE,
                    "tooltip": "接口站点。默认按密钥自动识别（拿不存在的模型名探一下，不扣额度）；"
                               "识别不准时手动指定。两站的模型路径相同，但大模型清单不同",
                }),
                # v2.26.0：四类模型分开指定，一份配置就能同时喂文本 / 图像 / 音频 / 视频节点
                "text_model": ("COMBO", {
                    "options": [NO_PICK] + choice_options("text"),
                    "default": NO_PICK,
                    "tooltip": "文案模型（走 llm 域名）。不指定 = 用上面的内置模型或留空",
                }),
                "image_model": ("COMBO", {
                    "options": [NO_PICK] + choice_options("image"),
                    "default": NO_PICK,
                    "tooltip": "图像模型。不指定 = 用上面的内置模型",
                }),
                "audio_model": ("COMBO", {
                    "options": [NO_PICK] + choice_options("audio"),
                    "default": NO_PICK,
                    "tooltip": "音频模型（Doubao 语音 / Suno 歌曲）。不指定 = 用上面的内置模型",
                }),
                "video_model": ("COMBO", {
                    "options": [NO_PICK] + choice_options("video"),
                    "default": NO_PICK,
                    "tooltip": "视频模型。不指定 = 用上面的内置模型",
                }),
            },
        }

    def build(
        self,
        rh_model,
        api_key="",
        timeout=120,
        max_retries=2,
        proxy="",
        advanced=False,
        api_key_file="",
        key_name=NO_KEY_NAME,
        show_template=True,
        site=AUTO_SITE,
        text_model=NO_PICK,
        image_model=NO_PICK,
        audio_model=NO_PICK,
        video_model=NO_PICK,
    ):
        entry = resolve(rh_model)
        # 先把配置对象建起来（密钥、超时、代理都要用到），地址随后按站点定。
        cfg = build_config(
            base_url=base_for(entry, "ai"),
            api_key=api_key,
            timeout=timeout,
            max_retries=max_retries,
            proxy=proxy,
            extra_headers="{}",
            key_file=api_key_file,
            key_name=key_name,
        )

        # 站点：手动指定就用指定的；默认按密钥识别（两站密钥不通用）。
        site_code = site_of_choice(site)
        site_note = ""
        if not site_code:
            site_code, site_note, verdict = detect_site(
                cfg.api_key, proxy=cfg.proxy, timeout=min(float(cfg.timeout), 30.0)
            )
            if verdict == "reject":
                raise ConfigError(f"RunningHub 站点识别失败：{site_note}")
            if not site_code:
                # 网络不通 / 限流：不拦着跑，先按 .ai 走，真 401 会再提示
                print(f"[CaiZidong视觉工场] 提示：{site_note}；本次先按 {site_label('ai')} 发", flush=True)
                site_code = "ai"
            else:
                print(f"[CaiZidong视觉工场] 站点：{site_label(site_code)}（{site_note}）", flush=True)

        # 文本模型在 llm{runninghub.ai|.cn}/v1，图像 / 视频 / 音频在站点主域，
        # 两者不是同一台服务：往主站发 /chat/completions 只会拿到 401。
        target_base = base_for(entry, site_code)
        # 这个节点的地址是定死的：站点密钥只配自己的站点，密钥文件里那条哪怕写的是另一站
        # 也不跟着走，否则会把 .ai 的密钥发到 .cn 去（两边密钥不通用）。
        if cfg.base_url.rstrip("/") != target_base.rstrip("/"):
            source_entry = find_key_entry(key_name, api_key_file)
            if source_entry is not None and source_entry.base_url:
                print(
                    f"[CaiZidong视觉工场] 提示：这个节点固定用 {target_base}，"
                    f"密钥文件里那条写的「{cfg.base_url}」已忽略（只借用密钥）",
                    flush=True,
                )
            cfg.base_url = target_base

        # 文本模型站间不通用：.cn 的 31 个大模型里没有 GPT 6.2 / Gemini 3.5，先提醒
        warning = text_site_warning(entry, site_code)
        if warning:
            print(f"[CaiZidong视觉工场] 注意：{warning}", flush=True)

        kind_cn = KIND_LABELS.get(entry["kind"], entry["kind"])
        # v2.21.0：把「这是 RunningHub 的哪个模型、走哪个路径」写进配置对象，
        # 图像 / 视频节点拿到后就不走 OpenAI 兼容接口，改走任务式提交 + 轮询
        cfg.protocol = "runninghub"
        cfg.rh_site = site_code
        # v2.26.0：四类各登记一条目标（路径 + 模型名 + 这一类该用的地址）。
        # 文本在 llm 域名，图像 / 音频 / 视频在站点主域，所以地址也按类存。
        targets: dict[str, dict[str, str]] = {
            entry["kind"]: {
                "label": entry["label"],
                "model": entry["model"],
                "path": entry["path"] or "",
                "base": target_base,
            }
        }
        for kind, pick in (
            ("text", text_model),
            ("image", image_model),
            ("audio", audio_model),
            ("video", video_model),
        ):
            choice = str(pick or "").strip()
            if not choice or choice == NO_PICK:
                continue
            picked = resolve(choice)
            if picked["kind"] != kind:
                raise ConfigError(
                    f"「{KIND_LABELS.get(kind, kind)}模型」这一栏里选的是「{picked['label']}」，"
                    f"那是{KIND_LABELS.get(picked['kind'], picked['kind'])}类模型，请换一个"
                )
            targets[kind] = {
                "label": picked["label"],
                "model": picked["model"],
                "path": picked["path"] or "",
                "base": base_for(picked, site_code),
            }
            extra_warning = text_site_warning(picked, site_code)
            if extra_warning:
                print(f"[CaiZidong视觉工场] 注意：{extra_warning}", flush=True)

        primary = targets[entry["kind"]]
        cfg.base_url = primary["base"]
        cfg.rh_path = primary["path"]
        cfg.rh_kind = entry["kind"]
        cfg.rh_model = primary["model"]
        cfg.rh_targets = targets
        cfg.models = {k: v["model"] for k, v in targets.items()}
        template = template_json(entry, target_base) if show_template else ""
        masked = f"{cfg.api_key[:4]}***{cfg.api_key[-4:]}" if len(cfg.api_key) > 8 else ("已设置" if cfg.api_key else "未设置")
        print(
            f"[CaiZidong视觉工场] RH 配置：{kind_cn} · {entry['label']}（{entry['model']}）"
            f" → {entry['path'] or target_base + '/chat/completions'}"
            f" | 站点 {site_label(site_code)} | key={masked}",
            flush=True,
        )
        if len(targets) > 1:
            lines = [
                f"{KIND_LABELS.get(k, k)}={v['model']}" for k, v in targets.items() if k != entry["kind"]
            ]
            print(f"[CaiZidong视觉工场] 另挂：" + " · ".join(lines), flush=True)
        if not cfg.api_key:
            print(
                f"[CaiZidong视觉工场] 提示：没读到 RunningHub 密钥。可在节点里填，或在 api_key.txt 里加一段 "
                f"[RH-AI] 接口地址 = {base_for(entry, 'ai')} / 密钥 = ..."
                f"（.cn 站对应 [RH-CN] 接口地址 = {base_for(entry, 'cn')} / 密钥 = ...）",
                flush=True,
            )
        return (cfg, entry["model"], entry["path"], kind_cn, template)


NODE_CLASS_MAPPINGS = {"DraftbenchRHConfig": DraftbenchRHConfigNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DraftbenchRHConfig": "CaiZidong视觉工场 RH 配置"}
