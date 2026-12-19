"""图像 / 音频 / 视频编解码工具。

对 ComfyUI 侧的数据格式：
- IMAGE : torch.Tensor [B, H, W, C]，float32，0~1
- AUDIO : dict {"waveform": Tensor[B, C, T], "sample_rate": int}
- VIDEO : comfy_api.latest.InputImpl.VideoInput 实例（0.3.60+ / 0.47 实测可用）
"""

from __future__ import annotations

import base64
import io
import os
import time
import uuid
from typing import Any, List, Optional, Tuple

import numpy as np
import torch
from PIL import Image

try:
    import folder_paths
except ImportError:  # 单测环境
    folder_paths = None  # type: ignore

_MP4_MAX_MB = 50.0


# ---------------------------------------------------------------- 基础转换


def tensor_to_pil(image: torch.Tensor) -> Image.Image:
    """单个 [H, W, C] 张量 → PIL。"""
    arr = image.detach().float().cpu().clamp(0.0, 1.0).numpy()
    if arr.ndim == 4:
        arr = arr[0]
    if arr.shape[-1] == 1:
        arr = np.repeat(arr, 3, axis=-1)
    if arr.shape[-1] == 4:
        arr = arr[..., :3]
    return Image.fromarray((arr * 255.0 + 0.5).astype(np.uint8), mode="RGB")


def pil_to_tensor(image: Image.Image) -> torch.Tensor:
    arr = np.asarray(image.convert("RGB")).astype(np.float32) / 255.0
    return torch.from_numpy(arr).unsqueeze(0)


def ensure_rgb(image: torch.Tensor) -> torch.Tensor:
    """[B, H, W, C] 统一成 3 通道。

    宫格 / 排版合成这类节点的输出是 RGBA，混进 RGB 的 batch 里时 torch.cat 会报
    「Sizes of tensors must match except in dimension 0」。需要合批的地方先过一遍这个。
    """
    if image.shape[-1] == 3:
        return image
    if image.shape[-1] == 1:
        return image.repeat(1, 1, 1, 3)
    if image.shape[-1] >= 4:
        return image[..., :3]
    pad = 3 - int(image.shape[-1])
    return torch.cat([image, image[..., :1].repeat(1, 1, 1, pad)], dim=-1)


def bytes_to_tensor(data: bytes) -> torch.Tensor:
    return pil_to_tensor(Image.open(io.BytesIO(data)))


def pil_alpha_mask(image: Image.Image) -> Optional[torch.Tensor]:
    """取 PIL 图的透明通道 → MASK[H, W]；全不透明时返回 None。"""
    rgba = image.convert("RGBA")
    alpha = np.asarray(rgba.getchannel("A"), dtype=np.float32) / 255.0
    if float(alpha.min()) >= 0.999:
        return None
    return torch.from_numpy(alpha)


def bytes_to_tensor_with_mask(data: bytes) -> Tuple[torch.Tensor, Optional[torch.Tensor]]:
    """上游返回的图片字节 → (IMAGE[1,H,W,3], MASK[H,W] 或 None)。"""
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    return pil_to_tensor(image), pil_alpha_mask(image)


def tensor_with_mask_to_pil(image: torch.Tensor, mask: Optional[torch.Tensor] = None) -> Image.Image:
    """IMAGE[H,W,3] + 可选 MASK[H,W] → RGBA PIL（没有 mask 就是全不透明）。"""
    pil = tensor_to_pil(image)
    if mask is None:
        return pil.convert("RGBA")
    m = mask.detach().float().cpu()
    if m.ndim == 3:
        m = m[0]
    if tuple(m.shape) != (pil.height, pil.width):
        m = torch.nn.functional.interpolate(
            m.unsqueeze(0).unsqueeze(0), size=(pil.height, pil.width), mode="bilinear", antialias=True
        )[0, 0]
    alpha = Image.fromarray((m.clamp(0.0, 1.0).numpy() * 255.0 + 0.5).astype(np.uint8), mode="L")
    rgba = pil.convert("RGBA")
    rgba.putalpha(alpha)
    return rgba


def image_to_data_uri(image: torch.Tensor, fmt: str = "jpeg", quality: int = 92) -> str:
    """单张图 → data:image/...;base64,xxx"""
    pil = tensor_to_pil(image)
    buf = io.BytesIO()
    if fmt.lower() in ("jpg", "jpeg"):
        pil.save(buf, format="JPEG", quality=int(quality))
        mime = "image/jpeg"
    else:
        pil.save(buf, format="PNG")
        mime = "image/png"
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def image_batch_to_data_uris(image: torch.Tensor, fmt: str = "jpeg", quality: int = 92) -> List[str]:
    if image is None:
        return []
    if image.ndim == 3:
        image = image.unsqueeze(0)
    return [image_to_data_uri(image[i], fmt=fmt, quality=quality) for i in range(image.shape[0])]


# ---------------------------------------------------------------- 音频


def audio_to_wav_bytes(audio: Any) -> Optional[bytes]:
    """AUDIO dict → wav 二进制。取第一个样本，多声道下混为立体声。"""
    if not audio:
        return None
    if isinstance(audio, (bytes, bytearray)):
        return bytes(audio)
    if not isinstance(audio, dict):
        return None
    waveform = audio.get("waveform")
    sample_rate = int(audio.get("sample_rate") or 44100)
    if waveform is None or not torch.is_tensor(waveform):
        return None
    wf = waveform.detach().float().cpu()
    if wf.ndim == 3:
        wf = wf[0]
    if wf.ndim == 1:
        wf = wf.unsqueeze(0)
    if wf.shape[0] > 2:  # 多声道下混
        wf = wf.mean(dim=0, keepdim=True).repeat(2, 1) if wf.shape[0] > 1 else wf
    wf = wf.clamp(-1.0, 1.0)

    buf = io.BytesIO()
    try:
        import torchaudio

        torchaudio.save(buf, wf, sample_rate, format="wav")
        return buf.getvalue()
    except Exception:
        pass
    # 兜底：手写 16bit PCM wav 头
    import wave
    import struct

    pcm = (wf.t().numpy() * 32767.0).astype("<i2").tobytes()
    channels = int(wf.shape[0])
    with wave.open(buf, "wb") as wf_out:
        wf_out.setnchannels(channels)
        wf_out.setsampwidth(2)
        wf_out.setframerate(sample_rate)
        wf_out.writeframes(pcm)
    return buf.getvalue()


def audio_bytes_to_audio(data: bytes) -> dict:
    """mp3 / wav / ogg 二进制 → ComfyUI 原生 AUDIO（waveform [1,C,T] + sample_rate）。

    先走 torchaudio（ComfyUI 自带），解不动再退 av（mp3 编码器更全）。
    """
    if not data:
        raise ValueError("音频数据是空的")
    buf = io.BytesIO(data)
    try:
        import torchaudio

        waveform, sample_rate = torchaudio.load(buf)
        if waveform.ndim == 1:
            waveform = waveform.unsqueeze(0)
        if waveform.shape[0] > 2:  # 多声道下混成立体声
            waveform = waveform.mean(dim=0, keepdim=True).repeat(2, 1)
        return {"waveform": waveform.float().unsqueeze(0), "sample_rate": int(sample_rate)}
    except Exception:
        buf.seek(0)

    import av

    chunks: List[torch.Tensor] = []
    sample_rate = 44100
    with av.open(buf) as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError("这段文件里没有音轨")
        sample_rate = int(stream.rate or 44100)
        for frame in container.decode(stream):
            array = frame.to_ndarray()
            tensor = torch.from_numpy(np.asarray(array, dtype="float32"))
            if tensor.ndim == 1:
                tensor = tensor.unsqueeze(0)
            # av 给的是整数 PCM（按采样位深），归一到 -1..1
            if tensor.abs().max() > 1.5:
                depth = int(getattr(frame.format, "bytes", 2) or 2)
                tensor = tensor / float(2 ** (8 * depth - 1))
            chunks.append(tensor)
    if not chunks:
        raise ValueError("没解出任何音频帧")
    waveform = torch.cat(chunks, dim=1)
    if waveform.shape[0] > 2:
        waveform = waveform.mean(dim=0, keepdim=True).repeat(2, 1)
    return {"waveform": waveform.unsqueeze(0), "sample_rate": sample_rate}


def merge_audio_batch(items: List[dict]) -> dict:
    """多条 AUDIO 合成一个 batch（长度不同就补零到最后一条），给「歌曲」节点一次出两首用。"""
    usable = [i for i in items if isinstance(i, dict) and torch.is_tensor(i.get("waveform"))]
    if not usable:
        raise ValueError("没有可合并的音频")
    sample_rate = int(usable[0].get("sample_rate") or 44100)
    waves = []
    for item in usable:
        wf = item["waveform"].detach().float().cpu()
        if wf.ndim == 2:
            wf = wf.unsqueeze(0)
        if int(item.get("sample_rate") or sample_rate) != sample_rate:
            # 采样率不一致就线性重采样，别把两条拼出变速怪音
            target = int(wf.shape[-1] * sample_rate / int(item["sample_rate"]))
            wf = torch.nn.functional.interpolate(wf, size=target, mode="linear", align_corners=False)
        if wf.shape[1] == 1:
            wf = wf.repeat(1, 2, 1)
        waves.append(wf)
    longest = max(int(w.shape[-1]) for w in waves)
    padded = []
    for w in waves:
        if int(w.shape[-1]) < longest:
            w = torch.nn.functional.pad(w, (0, longest - int(w.shape[-1])))
        padded.append(w[:, :2, :])
    return {"waveform": torch.cat(padded, dim=0), "sample_rate": sample_rate}


# ---------------------------------------------------------------- 视频


def _resolve_source(video: Any, video_path: str = "") -> Any:
    """把 VIDEO 对象 / 路径字符串统一成 av.open 能吃的输入。"""
    if video is not None:
        if isinstance(video, (str, os.PathLike)):
            return str(video)
        if hasattr(video, "get_stream_source"):
            return video.get_stream_source()
        if isinstance(video, (bytes, bytearray)):
            return io.BytesIO(bytes(video))
    path = (video_path or "").strip()
    if path:
        if not os.path.isabs(path) and folder_paths is not None:
            # 允许填 ComfyUI/input 下的相对文件名
            candidate = os.path.join(folder_paths.get_input_directory(), path)
            if os.path.exists(candidate):
                return candidate
        return path
    return None


def sample_video_frames(
    video: Any,
    video_path: str = "",
    max_frames: int = 6,
    max_side: int = 768,
    frame_cap: int = 2400,
) -> Tuple[List[Image.Image], float]:
    """均匀抽帧，返回 (PIL 列表, 视频时长秒)。"""
    import av

    source = _resolve_source(video, video_path)
    if source is None:
        return [], 0.0

    container = av.open(source)
    try:
        stream = container.streams.video[0]
        fps = float(stream.average_rate) if stream.average_rate else 24.0
        frames: List[np.ndarray] = []
        for frame in container.decode(stream):
            frames.append(frame.to_ndarray(format="rgb24"))
            if len(frames) >= frame_cap:
                break
        if not frames:
            return [], 0.0
        duration = len(frames) / fps if fps > 0 else 0.0
        count = max(1, min(int(max_frames), len(frames)))
        if count == len(frames):
            idx = list(range(len(frames)))
        else:
            step = (len(frames) - 1) / max(1, count - 1)
            idx = sorted({int(round(i * step)) for i in range(count)})
        out: List[Image.Image] = []
        for i in idx:
            img = Image.fromarray(frames[i], mode="RGB")
            if max(img.size) > max_side:
                ratio = max_side / max(img.size)
                img = img.resize((max(1, int(img.width * ratio)), max(1, int(img.height * ratio))), Image.LANCZOS)
            out.append(img)
        return out, duration
    finally:
        container.close()


def frames_to_data_uris(frames: List[Image.Image], quality: int = 88) -> List[str]:
    uris = []
    for img in frames:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=int(quality))
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        uris.append(f"data:image/jpeg;base64,{b64}")
    return uris


def video_to_bytes(video: Any, video_path: str = "", max_mb: float = _MP4_MAX_MB) -> Optional[bytes]:
    """整段视频读成 bytes，用于 base64 直传。"""
    source = _resolve_source(video, video_path)
    if source is None:
        return None
    if isinstance(source, io.BytesIO):
        data = source.getvalue()
    elif isinstance(source, (bytes, bytearray)):
        data = bytes(source)
    else:
        size = os.path.getsize(source)
        if size > max_mb * 1024 * 1024:
            raise ValueError(f"视频体积 {size / 1024 / 1024:.1f}MB 超过 {max_mb:.0f}MB 直传上限，请改用抽帧模式")
        with open(source, "rb") as fh:
            data = fh.read()
    if len(data) > max_mb * 1024 * 1024:
        raise ValueError(f"视频超过 {max_mb:.0f}MB 直传上限，请改用抽帧模式")
    return data


def video_duration(video: Any, video_path: str = "") -> float:
    if video is not None and hasattr(video, "get_duration"):
        try:
            return float(video.get_duration())
        except Exception:
            pass
    _, duration = sample_video_frames(video, video_path, max_frames=1, max_side=64, frame_cap=48)
    return duration


# ---------------------------------------------------------------- 落盘 / 预览


def output_dir(sub: str = "") -> str:
    base = folder_paths.get_output_directory() if folder_paths else os.path.abspath("./output")
    path = os.path.join(base, sub) if sub else base
    os.makedirs(path, exist_ok=True)
    return path


def unique_name(prefix: str, ext: str) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return f"{prefix}_{stamp}_{uuid.uuid4().hex[:6]}{ext}"


def save_bytes(data: bytes, prefix: str = "draftbench", subdir: str = "", ext: str = ".bin") -> str:
    """保存到 ComfyUI/output 下，返回绝对路径。"""
    folder = output_dir(subdir)
    stem = os.path.basename(prefix) or "draftbench"
    name = unique_name(stem, ext)
    full = os.path.join(folder, name)
    with open(full, "wb") as fh:
        fh.write(data)
    return full


def save_preview_ui(tensor: torch.Tensor, subdir: str = "draftbench") -> List[dict]:
    """把张量存到 temp 目录，返回可直接塞进 ui.images 的条目列表。"""
    if tensor is None:
        return []
    temp = folder_paths.get_temp_directory() if folder_paths else os.path.abspath("./temp")
    folder = os.path.join(temp, subdir)
    os.makedirs(folder, exist_ok=True)
    entries = []
    batch = tensor.unsqueeze(0) if tensor.ndim == 3 else tensor
    for i in range(min(batch.shape[0], 4)):
        name = unique_name("preview", ".png")
        tensor_to_pil(batch[i]).save(os.path.join(folder, name))
        entries.append({"filename": name, "subfolder": subdir, "type": "temp"})
    return entries


def save_rgba_preview(image: Image.Image, subdir: str = "draftbench_export") -> dict:
    """保留透明通道的预览图，塞进 ui.images 用。"""
    temp = folder_paths.get_temp_directory() if folder_paths else os.path.abspath("./temp")
    folder = os.path.join(temp, subdir)
    os.makedirs(folder, exist_ok=True)
    name = unique_name("export", ".png")
    image.convert("RGBA").save(os.path.join(folder, name), format="PNG")
    return {"filename": name, "subfolder": subdir, "type": "temp"}


def make_video_output(path: str):
    """构造 ComfyUI 原生 VIDEO 对象；老版本降级为路径字符串。"""
    try:
        from comfy_api.latest import InputImpl

        return InputImpl.VideoFromFile(path)
    except Exception:
        return path