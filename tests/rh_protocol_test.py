"""一次性校验：RunningHub 协议分支（离线，不联网、不扣费）。"""

import importlib.util
import io
import math
import os
import sys

PKG_DIR = r"C:\Users\miant\Doubao\chats\2026-12-09\new-chat\ComfyUI-Draftbench"

spec = importlib.util.spec_from_file_location(
    "comfy_draftbench", os.path.join(PKG_DIR, "__init__.py"), submodule_search_locations=[PKG_DIR]
)
pkg = importlib.util.module_from_spec(spec)
sys.modules["comfy_draftbench"] = pkg
spec.loader.exec_module(pkg)

from comfy_draftbench.draftbench import rh_client
from comfy_draftbench.draftbench.config import APIConfig
from comfy_draftbench.nodes import image_node, video_node

ok = []


def check(name, cond, extra=""):
    if not cond:
        raise AssertionError(f"{name} 失败 {extra}")
    ok.append(name)


# ---------- 1) 请求体写法 ----------
b = rh_client.image_body("/rhart-image-g-2.6/sunburst/text-to-image", "猫", "3:4", "2k", "1536x2048", ["https://x/a.png"])
check("2.6 用 size 不用 aspectRatio", b["size"] == "1536x2048" and "aspectRatio" not in b and b["imageUrls"])

b = rh_client.image_body("/rhart-image-g-2.5/sunburst/text-to-image", "猫", "3:4", "2k", "1536x2048", [])
check("2.5 用 aspectRatio + resolution", b["aspectRatio"] == "3:4" and b["resolution"] == "2k" and "size" not in b)

b = rh_client.image_body("/seedream-v5.5/image-to-image", "猫", "9:16", "2k", "1152x2048", ["https://x/a.png"])
check("seedream 大写档位 + width/height", b["resolution"] == "2K" and b["width"] == 1152 and b["height"] == 2048 and b["outputFormat"] == "png")

b = rh_client.image_body("/youchuan/text-to-image-v81", "猫", "1:1", "4k", "2048x2048", ["https://x/a.png"])
check("youchuan v8.1 只发 aspectRatio + hd/iw", "resolution" not in b and b["hd"] is True and b["iw"] == 1 and b["aspectRatio"] == "1:1")

b = rh_client.image_body("/youchuan/text-to-image-v7", "猫", "1:1", "2k", "1024x1024", [])
check("youchuan v7 不带 hd", "hd" not in b)

b = rh_client.video_body("/minimax/hailuo-h3/image-to-video", "动", "1080p", "16:9", 5, first_frame="https://x/f.png")
check("H3 图生：2K + 首帧 + 不带 ratio", b["resolution"] == "2K" and b["firstFrameUrl"] and "ratio" not in b)

b = rh_client.video_body("/alibaba/happywan-standard/text-to-video", "动", "2k", "21:9", 60, generate_audio=False)
check("万相：降 1080p + 时长夹 45 + audio 布尔", b["resolution"] == "1080p" and b["duration"] == 45 and b["audio"] is False)

b = rh_client.video_body("/minimax/hailuo-h3/multimodal-to-video", "动", "768p", "9:16", 3, image_urls=["https://x/a.png"], audio_urls=["https://x/a.mp3"])
check("H3 参考：ratio + imageUrls + audioUrls + 时长夹 5", b["ratio"] == "9:16" and b["duration"] == 5 and b["imageUrls"] and b["audioUrls"])


# ---------- 2) 提交 / 轮询 / 失败 ----------
class FakeResp:
    def __init__(self, payload):
        self.payload = payload


state = {"n": 0}


def fake_request_json(session, cfg, method, url, payload=None, headers=None):
    if url.endswith("/query"):
        state["n"] += 1
        if state["n"] < 2:
            return {"taskId": "t1", "status": "RUNNING"}
        return {"taskId": "t1", "status": "SUCCESS", "results": [{"url": "https://x/out.png", "outputType": "image"}]}
    return {"taskId": "t1", "status": "QUEUED"}


cfg = APIConfig(base_url="https://www.runninghub.ai", api_key="k")
cfg.protocol = "runninghub"
cfg.rh_path = "/rhart-image-g-2.5/sunburst/text-to-image"

rh_client.request_json = fake_request_json
got = rh_client.run(None, cfg, cfg.rh_path, {"prompt": "猫"}, poll_interval=1, max_wait=30)
check("run 拿到结果", got["urls"] == ["https://x/out.png"] and got["taskId"] == "t1")


def fail_request_json(session, cfg, method, url, payload=None, headers=None):
    if url.endswith("/query"):
        return {"status": "FAILED", "failedReason": {"reason": "prompt 含敏感词", "node_name": "KSampler"}}
    return {"taskId": "t2"}


rh_client.request_json = fail_request_json
try:
    rh_client.run(None, cfg, cfg.rh_path, {"prompt": "猫"}, poll_interval=1, max_wait=10)
    raise AssertionError("失败任务没有抛错")
except RuntimeError as exc:
    check("失败把人话带出来", "prompt 含敏感词" in str(exc) and "KSampler" in str(exc), str(exc))


# ---------- 3) 图像节点分支 ----------
class FakeImgCfg(APIConfig):
    pass


img_calls = {"n": 0}


def fake_img_run(session, cfg, path, body, **kw):
    img_calls["n"] += 1
    return {"taskId": "t9", "urls": ["https://x/a.png"], "results": [{"url": "https://x/a.png", "outputType": "image"}], "waited": 1.0}


png = io.BytesIO()
from PIL import Image as _PILImage

_PILImage.new("RGB", (8, 8), "red").save(png, format="PNG")
image_node.rh_run = fake_img_run
image_node.download_bytes = lambda *a, **k: png.getvalue()
image_node._public_urls = lambda batch, what="参考图": []

node = image_node.DraftbenchImageNode()
blobs, urls = node._rh_images(None, cfg, "画只猫", None, "rh-gpt-image-2.5-sunburst-t2i", "9:16", 2.0, "1152x2048", False, 1, "{}")
check("图像节点走 RH 出图", len(blobs) == 1 and urls == ["https://x/a.png"] and blobs[0][:4] == b"\x89PNG")

blobs, urls = node._rh_images(None, cfg, "画只猫", None, "m", "9:16", 2.0, "1152x2048", False, 3, "{}")
check("n=3 提交三次", img_calls["n"] == 4 and len(blobs) == 3)

# ---------- 4) 视频节点分支 ----------
vid_calls = {"body": None}


def fake_vid_run(session, cfg, path, body, **kw):
    vid_calls["body"] = body
    return {"taskId": "v1", "urls": ["https://x/v.mp4"], "results": [{"url": "https://x/v.mp4", "outputType": "video"}], "waited": 2.0}


video_node.rh_run = fake_vid_run
video_node.download_bytes = lambda *a, **k: b"\x00\x00\x00\x18ftypmp42"
vcfg = APIConfig(base_url="https://www.runninghub.ai", api_key="k")
vcfg.protocol = "runninghub"
vcfg.rh_path = "/minimax/hailuo-h3/image-to-video"

vnode = video_node.DraftbenchVideoNode()
video_node._rh_upload = lambda items, label, ext=".png", mime="image/png", first_only=False: ["https://x/f.png"] if label == "首帧" else []
data = vnode._rh_video(None, vcfg, "让猫眨眼", "rh-hailuo-h3-i2v", {}, None, "frame" , None, None, 6, "2k", "16:9", True, "", "", 5, 900, "{}", "嵌入请求体")
check("视频节点走 RH 拿到 mp4", data[:4] == b"\x00\x00\x00\x18" and vid_calls["body"]["firstFrameUrl"] == "https://x/f.png" and vid_calls["body"]["duration"] == 6)

# ---------- 5) 语音节点 ----------
import torch
import numpy as np

from comfy_draftbench.nodes import song_node, speech_node


def make_wav(seconds=0.5, freq=440.0, sr=24000):
    """手写 16bit PCM wav：这台机器的 torchaudio 需要 torchcodec 才能存，改用标准库。"""
    import wave

    t = np.arange(int(sr * seconds), dtype=np.float32) / sr
    pcm = (np.sin(2 * np.pi * freq * t) * 0.5 * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sr)
        handle.writeframes(pcm)
    return buf.getvalue()


speech_calls = {}


def fake_speech_run(session, cfg, path, body, **kw):
    speech_calls.update(body)
    return {"taskId": "s1", "urls": ["https://x/a.mp3"], "results": [{"url": "https://x/a.mp3", "outputType": "audio"}], "waited": 1.0}


speech_node.rh_run = fake_speech_run
speech_node.download_bytes = lambda *a, **k: make_wav()
scfg = APIConfig(base_url="https://www.runninghub.ai", api_key="k")
scfg.protocol = "runninghub"
scfg.rh_path = "/bytedance/doubao-seed-tts-2.0"
scfg.models = {"audio": "rh-doubao-tts-2.0"}

snode = speech_node.DraftbenchSpeechNode()
out = snode.speak(scfg, "你好，这是测试。", "", speaker="zh_male_shaonianzixin_uranus_bigtts", format="mp3", sample_rate=24000, speech_rate=10)
audio, info = out["result"]
check("语音节点出 AUDIO", torch.is_tensor(audio["waveform"]) and audio["sample_rate"] == 24000 and audio["waveform"].shape[0] == 1)
check("语音请求体字段", speech_calls["text"] == "你好，这是测试。" and speech_calls["speechRate"] == 10 and speech_calls["sampleRate"] == 24000 and speech_calls["speaker"].endswith("_bigtts"))

# v2.25.0：非 RH 配置改走 OpenAI 兼容的 /audio/speech
openai_tts = {}
_orig_request_bytes = speech_node.request_bytes


def fake_request_bytes(session, cfg, method, url, payload=None, **kw):
    openai_tts.update({"method": method, "url": url, "body": payload})
    return make_wav()


speech_node.request_bytes = fake_request_bytes
try:
    ocfg = APIConfig(base_url="https://api.example.com/v1", api_key="k")
    ocfg.models = {"audio": "gpt-4o-mini-tts"}
    oout = snode.speak(ocfg, "你好", "", format="mp3", speech_rate=-20)
    oaudio, _ = oout["result"]
    check("非 RH 配置走 /audio/speech", openai_tts["url"].endswith("/v1/audio/speech"))
    check("OpenAI TTS 请求体", openai_tts["body"]["model"] == "gpt-4o-mini-tts"
          and openai_tts["body"]["input"] == "你好"
          and openai_tts["body"]["voice"] == "alloy"
          and abs(openai_tts["body"]["speed"] - 0.8) < 1e-6)
    check("OpenAI TTS 出 AUDIO", torch.is_tensor(oaudio["waveform"]))
finally:
    speech_node.request_bytes = _orig_request_bytes

# ---------- 6) 歌曲节点 ----------
song_calls = {}


def fake_song_run(session, cfg, path, body, **kw):
    song_calls.update(body)
    return {
        "taskId": "m1",
        "urls": ["https://x/1.mp3", "https://x/2.mp3", "https://x/1.jpg", "https://x/2.jpg"],
        "results": [
            {"url": "https://x/1.mp3", "outputType": "audio"},
            {"url": "https://x/2.mp3", "outputType": "audio"},
            {"url": "https://x/1.jpg", "outputType": "image"},
            {"url": "https://x/2.jpg", "outputType": "image"},
        ],
        "waited": 1.0,
    }


song_node.rh_run = fake_song_run
song_node.download_bytes = lambda session, cfg, url, max_mb=0: (
    make_wav(0.3 if url.endswith("1.mp3") else 0.5) if url.endswith(".mp3") else _cover_png()
)


def _cover_png():
    buf = io.BytesIO()
    _PILImage.new("RGB", (16, 16), "blue").save(buf, format="PNG")
    return buf.getvalue()


mcfg = APIConfig(base_url="https://www.runninghub.ai", api_key="k")
mcfg.protocol = "runninghub"
mcfg.rh_path = "/rhart-audio/suno-v5/custom"
mcfg.models = {"audio": "rh-suno-custom-v5"}

mnode = song_node.DraftbenchSongNode()
out = mnode.compose(mcfg, "夏夜", "[Verse]\n晚风轻轻\n[Chorus]\n夏夜不眠", "pop, acoustic")
song_audio, covers, info = out["result"]
check("歌曲输出两首（batch=2，补零对齐）", song_audio["waveform"].shape[0] == 2 and song_audio["waveform"].shape[-1] == int(0.5 * 24000))
check("歌曲封面两张", covers.shape[0] == 2 and covers.shape[1] == 16)
check("歌曲请求体三项必填", song_calls["title"] == "夏夜" and song_calls["tags"] == "pop, acoustic" and "[Chorus]" in song_calls["prompt"])

try:
    mnode.compose(mcfg, "只有歌名", "", "")
    raise AssertionError("缺歌词 / 风格没有拦住")
except ValueError as exc:
    check("歌曲缺字段时点名缺哪个", "lyrics（歌词）" in str(exc) and "tags（风格）" in str(exc))


# ---------------- v2.23.0：文本模型换到 llm.runninghub.ai/v1 ----------------
from comfy_draftbench.draftbench import rh_presets
from comfy_draftbench.draftbench.http_api import _auth_message
from comfy_draftbench.nodes import rh_config_node

check(
    "文本模型地址走 llm 域名",
    rh_presets.base_for(rh_presets.find("openai/gpt-6.2-sol-saver")) == "https://llm.runninghub.ai/v1",
)
check(
    "图像 / 视频 / 音频仍走主站",
    all(
        rh_presets.base_for(rh_presets.find(mid)) == "https://www.runninghub.ai"
        for mid in ("rh-seedream-v5.5-t2i", "rh-hailuo-h3-t2v", "rh-doubao-tts-2.0")
    ),
)

cfg_node = rh_config_node.DraftbenchRHConfigNode()
text_cfg = cfg_node.build("文本｜GPT 6.2 Sol Saver · openai/gpt-6.2-sol-saver", api_key="k", site="runninghub.ai")[0]
check(
    "RH 配置（文本）拼出正确的 chat 地址",
    text_cfg.base_url == "https://llm.runninghub.ai/v1"
    and text_cfg.url("/chat/completions") == "https://llm.runninghub.ai/v1/chat/completions",
    text_cfg.url("/chat/completions"),
)
image_cfg = cfg_node.build("图像｜Seedream 5.5 文生图 · rh-seedream-v5.5-t2i", api_key="k", site="runninghub.ai")[0]
check(
    "RH 配置（图像）仍拼接 openapi/v2 地址",
    image_cfg.base_url == "https://www.runninghub.ai"
    and image_cfg.rh_path == "/seedream-v5.5/text-to-image",
    image_cfg.base_url,
)

check(
    "401 提示（llm 域名）点名密钥站点",
    "两" in _auth_message(401, "https://llm.runninghub.ai/v1/chat/completions", "Authorization Required")
    and "不通用" in _auth_message(401, "https://llm.runninghub.ai/v1/chat/completions", "Authorization Required"),
)
check(
    "401 提示（主站）说明没有 /chat/completions",
    "没有 /chat/completions" in _auth_message(401, "https://www.runninghub.ai/chat/completions", "Authorization Required"),
)
check("401 提示（别的域名）不乱猜", _auth_message(401, "https://api.example.com/v1/chat/completions", "x") == "")
check("额度类 403 不套用鉴权提示", _auth_message(403, "https://www.runninghub.ai/x", "overdraft") == "")


# ---------------- v2.24.0：两站（.ai / .cn）+ 按密钥识别 ----------------
from comfy_draftbench.draftbench import rh_site

check("站点下拉三项", rh_site.SITE_CHOICES == [rh_site.AUTO_SITE, "runninghub.ai", "runninghub.cn"], rh_site.SITE_CHOICES)
check(
    "下拉值 → 站点代码",
    rh_site.site_of_choice(rh_site.AUTO_SITE) == ""
    and rh_site.site_of_choice("runninghub.cn") == "cn"
    and rh_site.site_of_choice("runninghub.ai") == "ai",
)
check(
    "两站地址分开",
    rh_site.main_base("cn") == "https://www.runninghub.cn"
    and rh_site.llm_base("cn") == "https://llm.runninghub.cn/v1"
    and rh_site.main_base("ai") == "https://www.runninghub.ai",
)
check(
    "文本 / 图像在 .cn 的地址",
    rh_presets.base_for(rh_presets.find("deepseek/deepseek-v4.1-flash"), "cn") == "https://llm.runninghub.cn/v1"
    and rh_presets.base_for(rh_presets.find("rh-seedream-v5.5-t2i"), "cn") == "https://www.runninghub.cn",
)
check(
    "文本模型站间标注",
    rh_presets.text_site_warning(rh_presets.find("openai/gpt-6.2-sol-saver"), "cn") != ""
    and rh_presets.text_site_warning(rh_presets.find("deepseek/deepseek-v4.1-flash"), "cn") == ""
    and rh_presets.text_site_warning(rh_presets.find("rh-seedream-v5.5-t2i"), "cn") == "",
)

# 识别逻辑：把 _probe 换掉，绝不联网
_orig_probe = rh_site._probe
_orig_cache = rh_site._read_cache
_orig_write = rh_site._write_cache
rh_site._read_cache = lambda: {}
rh_site._write_cache = lambda tag, site: None
try:
    rh_site._probe = lambda site, key, proxy="", timeout=20.0: "miss" if site == "ai" else "hit"
    got, note, verdict = rh_site.detect_site("k" * 32, use_cache=False)
    check("识别到 .cn", got == "cn" and verdict == "hit", (got, note, verdict))

    rh_site._probe = lambda site, key, proxy="", timeout=20.0: "hit"
    got, _, verdict = rh_site.detect_site("k" * 32, use_cache=False)
    check("两站都认时优先 .ai", got == "ai" and verdict == "hit", got)

    rh_site._probe = lambda site, key, proxy="", timeout=20.0: "miss"
    got, note, verdict = rh_site.detect_site("k" * 32, use_cache=False)
    check("两站都不认 → reject", got == "" and verdict == "reject", (got, note))

    rh_site._probe = lambda site, key, proxy="", timeout=20.0: "unknown"
    got, note, verdict = rh_site.detect_site("k" * 32, use_cache=False)
    check("网络不明 → unknown 不误判", got == "" and verdict == "unknown", (got, note))
finally:
    rh_site._probe = _orig_probe
    rh_site._read_cache = _orig_cache
    rh_site._write_cache = _orig_write

# 手动指定 .cn：图像走 .cn 主站，文本走 .cn 的 llm 域名
cn_img = cfg_node.build("图像｜Seedream 5.5 文生图 · rh-seedream-v5.5-t2i", api_key="k", site="runninghub.cn")[0]
cn_txt = cfg_node.build("文本｜DeepSeek v4.1 Flash · deepseek/deepseek-v4.1-flash", api_key="k", site="runninghub.cn")[0]
check(
    "手动指定 .cn 的地址配对",
    cn_img.base_url == "https://www.runninghub.cn"
    and cn_txt.url("/chat/completions") == "https://llm.runninghub.cn/v1/chat/completions",
    (cn_img.base_url, cn_txt.url("/chat/completions")),
)

# 自动识别（把 detect_site 换掉）：配置节点要跟着站点改地址
_orig_detect = rh_config_node.detect_site
try:
    rh_config_node.detect_site = lambda key, proxy="", timeout=30.0: ("cn", "测试桩", "hit")
    auto_cfg = cfg_node.build("图像｜Seedream 5.5 文生图 · rh-seedream-v5.5-t2i", api_key="k")[0]
    check("自动识别后图像走 .cn", auto_cfg.base_url == "https://www.runninghub.cn", auto_cfg.base_url)

    rh_config_node.detect_site = lambda key, proxy="", timeout=30.0: ("", "两站都不认", "reject")
    try:
        cfg_node.build("图像｜Seedream 5.5 文生图 · rh-seedream-v5.5-t2i", api_key="k")
        raise AssertionError("识别失败时没有拦住")
    except Exception as exc:
        check("识别失败直接报错并说明原因", "站点识别失败" in str(exc) and "都不认" in str(exc), str(exc))

    rh_config_node.detect_site = lambda key, proxy="", timeout=30.0: ("", "超时", "unknown")
    weak = cfg_node.build("图像｜Seedream 5.5 文生图 · rh-seedream-v5.5-t2i", api_key="k")[0]
    check("识别不明时先按 .ai 兜底", weak.base_url == "https://www.runninghub.ai", weak.base_url)
finally:
    rh_config_node.detect_site = _orig_detect

# ---------- 8) v2.26.0：一份 RH 配置挂四类模型 ----------
from comfy_draftbench.draftbench import rh_presets  # noqa: E402
from comfy_draftbench.nodes import llm_node  # noqa: E402

image_choice = next(o for o in rh_presets.choice_options("image") if "seedream-v5.5" in o and "文生图" in o)
alt_choice = next(o for o in rh_presets.choice_options("image") if "gpt-image-2.0" in o and "文生图" in o)
text_choice = next(o for o in rh_presets.choice_options("text"))
audio_choice = next(o for o in rh_presets.choice_options("audio"))


def _model_of(choice):
    return choice.split(" · ")[-1].strip()


multi = cfg_node.build(
    image_choice,
    api_key="k" * 40,
    site="runninghub.ai",
    text_model=text_choice,
    image_model=image_choice,
    audio_model=audio_choice,
)[0]
check("RH 配置登记四类目标", set(multi.rh_targets) == {"image", "text", "audio"}, str(set(multi.rh_targets)))
check("RH 配置主地址仍在站点主域", multi.base_url == "https://www.runninghub.ai", multi.base_url)
check(
    "RH 配置里文本那一类在 llm 域名",
    multi.rh_targets["text"]["base"] == "https://llm.runninghub.ai/v1",
    multi.rh_targets["text"]["base"],
)
check(
    "按类型取路径",
    rh_client.rh_path(multi, "audio") == rh_presets.find(_model_of(audio_choice))["path"],
    rh_client.rh_path(multi, "audio"),
)

img_cfg = rh_client.resolve_for(multi, "image")
check(
    "图像节点拿到图像那一套",
    img_cfg.rh_path == rh_presets.find(_model_of(image_choice))["path"]
    and img_cfg.base_url == "https://www.runninghub.ai",
    img_cfg.rh_path,
)
txt_cfg = rh_client.resolve_for(multi, "text")
check("文本节点拿到 llm 那一套", txt_cfg.base_url == "https://llm.runninghub.ai/v1", txt_cfg.base_url)
video_cfg = rh_client.resolve_for(multi, "video")
check("没指定视频时退回配置本身的模型", video_cfg is multi, "不该换")

over_cfg = rh_client.resolve_for(multi, "image", _model_of(alt_choice))
check(
    "生成节点的模型名优先（连路径一起换）",
    over_cfg.rh_path == rh_presets.find(_model_of(alt_choice))["path"],
    over_cfg.rh_path,
)

multi_seen = {}


def _multi_run(session, cfg, path, body, **kw):
    multi_seen.update({"base": cfg.base_url, "path": path})
    return {
        "taskId": "m9",
        "waited": 1.0,
        "urls": ["https://x/a.mp3"],
        "results": [{"url": "https://x/a.mp3", "outputType": "audio"}],
    }


speech_node.rh_run = _multi_run
speech_node.download_bytes = lambda *a, **k: make_wav()
speech_node.DraftbenchSpeechNode().speak(multi, "你好", "", format="mp3", sample_rate=24000, speech_rate=0)
check(
    "语音节点自动取音频那一类",
    multi_seen["path"] == rh_presets.find(_model_of(audio_choice))["path"]
    and multi_seen["base"] == "https://www.runninghub.ai",
    str(multi_seen),
)
check(
    "文本节点会换成文本自己的模型",
    llm_node.resolve_for(multi, "text").rh_model == _model_of(text_choice),
)

print("全部通过：", len(ok), "项")
for name in ok:
    print("  [ok]", name)
