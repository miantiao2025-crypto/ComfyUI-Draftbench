"""离线自检：不联网，只验证导入、节点 schema、编解码工具和响应解析。

用法（在 ComfyUI 的 python 环境里跑）：
    python tests/smoke_test.py "I:/ComfyUI/ComfyUI"

第一个参数是 ComfyUI 根目录（含 folder_paths.py 的那一层），用于解析 folder_paths / comfy。
"""

from __future__ import annotations

import importlib.util
import inspect
import io
import json
import os
import sys

PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_package():
    spec = importlib.util.spec_from_file_location(
        "comfy_draftbench",
        os.path.join(PKG_DIR, "__init__.py"),
        submodule_search_locations=[PKG_DIR],
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["comfy_draftbench"] = module
    spec.loader.exec_module(module)
    return module


def check_schema(pkg):
    expected = {
        "DraftbenchConfig": ("API_CONFIG",),
        "DraftbenchText": ("STRING",),
        "DraftbenchImage": ("IMAGE", "STRING", "MASK"),
        "DraftbenchVideo": ("VIDEO", "STRING"),
        "DraftbenchPrompt": ("STRING", "IMAGE", "STRING", "STRING", "IMAGE", "IMAGE", "IMAGE", "IMAGE", "IMAGE", "IMAGE"),
        "DraftbenchPreview": ("STRING", "IMAGE", "STRING"),
        "DraftbenchExport": ("STRING",),
        "DraftbenchLongImage": ("IMAGE", "STRING"),
        "DraftbenchLayout": ("STRING", "IMAGE", "MASK", "STRING", "IMAGE", "IMAGE", "STRING"),
        "DraftbenchComposite": ("IMAGE", "STRING", "STRING"),
        "DraftbenchGrid": ("IMAGE", "STRING"),
        "DraftbenchUpload": ("STRING", "STRING"),
        "DraftbenchRHConfig": ("API_CONFIG", "STRING", "STRING", "STRING", "STRING"),
        "DraftbenchSpeech": ("AUDIO", "STRING"),
        "DraftbenchSong": ("AUDIO", "IMAGE", "STRING"),
    }
    for name, returns in expected.items():
        cls = pkg.NODE_CLASS_MAPPINGS[name]
        schema = cls.INPUT_TYPES()
        assert set(schema) <= {"required", "optional", "hidden"}, f"{name} INPUT_TYPES 结构异常"
        assert "required" in schema and "optional" in schema, f"{name} 缺 required / optional"
        assert tuple(cls.RETURN_TYPES) == returns, f"{name} 返回类型不符：{cls.RETURN_TYPES}"
        for group in schema.values():
            for key, spec in group.items():
                if isinstance(spec, tuple) and len(spec) == 2 and isinstance(spec[1], dict):
                    name_key = spec[0]
                    ok = isinstance(name_key, str) or isinstance(name_key, list)
                    assert ok, f"{name}.{key} 的类型声明不合法：{name_key!r}"
        print(f"  [ok] {name}: required={list(schema['required'])} optional={len(schema.get('optional', {}))} 个")

    # v2.11.0：宽高比要能以纯 STRING 接入点接进来（下拉框转输入会被类型校验挡掉）
    ratio_spec = pkg.NODE_CLASS_MAPPINGS["DraftbenchImage"].INPUT_TYPES()["optional"]["layout_ratio"]
    assert ratio_spec[0] == "STRING" and ratio_spec[1].get("forceInput") is True, "layout_ratio 必须是 forceInput 的 STRING 接入点"
    assert "layout_ratio" in inspect.signature(pkg.NODE_CLASS_MAPPINGS["DraftbenchImage"].generate).parameters, \
        "generate 没有接住 layout_ratio"
    print("  [ok] 版式框宽高比接入点（STRING · forceInput → generate）")

    # v2.20.0：RH 配置节点内置 RunningHub 清单——23 条全都能解析，且模板是合法 JSON
    rh_cls = pkg.NODE_CLASS_MAPPINGS["DraftbenchRHConfig"]
    rh_opts = rh_cls.INPUT_TYPES()["required"]["rh_model"][1]["options"]
    assert len(rh_opts) == 23, f"RunningHub 内置模型应为 23 条，实际 {len(rh_opts)}"
    rh = rh_cls()
    kinds = set()
    for one in rh_opts:
        cfg, model, path, kind_cn, template = rh.build(one, api_key="sk-smoke-test", site="runninghub.ai")
        # v2.23.0：文本走 llm.runninghub.ai/v1，其余走主站 openapi/v2
        want_base = "https://llm.runninghub.ai/v1" if kind_cn == "文本" else "https://www.runninghub.ai"
        assert cfg.base_url == want_base, (kind_cn, cfg.base_url)
        if kind_cn == "文本":
            assert cfg.url("/chat/completions") == "https://llm.runninghub.ai/v1/chat/completions", cfg.url("/chat/completions")
        assert model and kind_cn, (model, kind_cn)
        assert path.startswith("/") or path == "", f"{model} 的接口路径不对：{path}"
        kinds.add(kind_cn)
        payload = json.loads(template)
        assert payload["模型"] == model and payload["请求体"], payload.keys()
        assert "提交" in payload, f"{model} 模板缺提交说明"
    assert kinds == {"图像", "视频", "音频", "文本"}, f"四类应齐全，实际 {kinds}"
    print(f"  [ok] RH 配置（内置 23 个模型 · 四类齐全 · 模板均为合法 JSON）")

    # v2.14.0：画幅节点的分辨率 / 清晰度也走纯接入点
    optional = pkg.NODE_CLASS_MAPPINGS["DraftbenchImage"].INPUT_TYPES()["optional"]
    res_spec = optional["resolution_in"]
    assert res_spec[0] == "FLOAT" and res_spec[1].get("forceInput") is True, "resolution_in 必须是 forceInput 的 FLOAT 接入点"
    assert "resolution_in" in inspect.signature(pkg.NODE_CLASS_MAPPINGS["DraftbenchImage"].generate).parameters, \
        "图像节点 generate 没有接住 resolution_in"

    video_optional = pkg.NODE_CLASS_MAPPINGS["DraftbenchVideo"].INPUT_TYPES()["optional"]
    for key, want in (("aspect_in", "STRING"), ("size_in", "STRING")):
        spec = video_optional[key]
        assert spec[0] == want and spec[1].get("forceInput") is True, f"{key} 必须是 forceInput 的 {want} 接入点"
        assert key in inspect.signature(pkg.NODE_CLASS_MAPPINGS["DraftbenchVideo"].generate).parameters, \
            f"视频节点 generate 没有接住 {key}"

    # 画幅节点：一个比例 + 两套分辨率，输出的尺寸要和对应用户节点算得一样
    ratio_node = pkg.NODE_CLASS_MAPPINGS["DraftbenchRatio"]()
    ratio_schema = pkg.NODE_CLASS_MAPPINGS["DraftbenchRatio"].INPUT_TYPES()
    assert "ratio" in ratio_schema["required"], ratio_schema
    assert "image_resolution" in ratio_schema["optional"] and "video_resolution" in ratio_schema["optional"], ratio_schema
    out = ratio_node.build(ratio="9:16", image_resolution="1K", video_resolution="720p")
    assert out["result"][0] == "9:16" and abs(out["result"][1] - 1.0) < 1e-9 and out["result"][2] == "720p", out["result"]
    assert "768x1360" in out["result"][3], out["result"][3]
    assert "720x1280" in out["result"][3], out["result"][3]
    bigger = ratio_node.build(ratio="16:9", image_resolution="2K", video_resolution="1080p")["result"]
    assert abs(bigger[1] - 2.0) < 1e-9 and bigger[2] == "1080p", bigger
    assert "1080p" in bigger[3] or "1920x1080" in bigger[3], bigger[3]
    try:
        ratio_node.build(ratio="8:5")
        raise AssertionError("认不出的比例应当报错")
    except ValueError:
        pass
    print("  [ok] 画幅节点（比例共用 · 图像分辨率与视频清晰度分开 · 尺寸预览对齐两边节点）")


def check_config():
    from comfy_draftbench.draftbench.config import ConfigError, build_config

    cfg = build_config("https://gw.example.com/v1/", api_key="sk-test-1234567890", extra_headers='{"X-A":"1"}')
    assert cfg.url("/chat/completions") == "https://gw.example.com/v1/chat/completions"
    assert cfg.url("chat/completions") == "https://gw.example.com/v1/chat/completions"
    assert cfg.url("https://cdn.x.com/a.mp4") == "https://cdn.x.com/a.mp4"
    assert cfg.headers()["Authorization"] == "Bearer sk-test-1234567890"
    assert cfg.extra_headers["X-A"] == "1"
    for bad in ("", "gw.example.com/v1"):
        try:
            build_config(bad)
        except ConfigError:
            pass
        else:
            raise AssertionError(f"非法 base_url 未被拦截：{bad!r}")
    print("  [ok] 配置拼接与校验")


def check_key_sources():
    """密钥三层：节点输入 > 本地文件 > 环境变量。"""
    import os
    import tempfile

    from comfy_draftbench.draftbench.config import (
        ENV_KEY_FILE,
        build_config,
        key_file_candidates,
        read_key_file,
        resolve_api_key_with_source,
    )

    tmp = tempfile.mkdtemp(prefix="draftbench_key_")
    plain = os.path.join(tmp, "plain.txt")
    with open(plain, "w", encoding="utf-8") as fh:
        fh.write("\ufeff# 注释行\n\n  sk-from-file-0001  \n")
    eq = os.path.join(tmp, "eq.txt")
    with open(eq, "w", encoding="utf-8") as fh:
        fh.write('API_KEY="sk-quoted-0002"\n')

    assert read_key_file(plain) == "sk-from-file-0001", read_key_file(plain)
    assert read_key_file(eq) == "sk-quoted-0002", read_key_file(eq)
    assert read_key_file(os.path.join(tmp, "missing.txt")) == ""

    # 节点输入最高：有它就完全不看文件
    key, source = resolve_api_key_with_source("sk-widget-0003", plain)
    assert key == "sk-widget-0003" and source == "节点输入", (key, source)

    # 其次文件（显式路径）
    key, source = resolve_api_key_with_source("", plain)
    assert key == "sk-from-file-0001" and "plain.txt" in source, (key, source)

    # 环境变量 DRAFTBENCH_KEY_FILE 指向的文件也能用
    os.environ[ENV_KEY_FILE] = eq
    try:
        key, source = resolve_api_key_with_source("")
        assert key == "sk-quoted-0002" and "eq.txt" in source, (key, source)
        assert any(p.endswith("api_key.txt") for p in key_file_candidates())
    finally:
        os.environ.pop(ENV_KEY_FILE, None)

    # build_config 透传来源与优先级
    cfg = build_config("https://gw.example.com/v1", api_key="", key_file=plain)
    assert cfg.api_key == "sk-from-file-0001", cfg.api_key
    assert "plain.txt" in cfg.api_key_source, cfg.api_key_source

    # 最后才是环境变量；DRAFTBENCH_API_KEY 优先于 COMFY_API_KEY
    # 本机可能真的存在 ~/.draftbench/api_key，这里把候选路径固定成临时文件，避免受环境影响
    import comfy_draftbench.draftbench.config as _cf

    original_candidates = _cf.key_file_candidates
    _cf.key_file_candidates = lambda explicit="": [os.path.join(tmp, "missing.txt")]
    old = {k: os.environ.get(k) for k in ("DRAFTBENCH_API_KEY", "COMFY_API_KEY")}
    try:
        os.environ["COMFY_API_KEY"] = "sk-env-comfy"
        os.environ["DRAFTBENCH_API_KEY"] = "sk-env-draftbench"
        key, source = resolve_api_key_with_source("", os.path.join(tmp, "missing.txt"))
        assert key == "sk-env-draftbench" and "DRAFTBENCH_API_KEY" in source, (key, source)
    finally:
        _cf.key_file_candidates = original_candidates
        for name, value in old.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    print("  [ok] 密钥三层来源（节点 > 文件 > 环境变量）")


def check_key_entries():
    """密钥文件的命名条目：Key名称 + 接口地址 + 密钥，并验证按名称选择。"""
    import os
    import tempfile

    from comfy_draftbench.draftbench.config import (
        NO_KEY_NAME,
        build_config,
        key_name_options,
        load_key_entries,
        parse_key_entries,
    )

    text = (
        "# CaiZidong视觉工场密钥配置\n"
        "\n"
        "[主网关]\n"
        "接口地址 = https://gw-a.example.com/v1\n"
        "密钥 = sk-main-0001\n"
        "\n"
        "[备用网关]\n"
        "base_url = https://gw-b.example.com/v1\n"
        "api_key = \"sk-backup-0002\"\n"
        "Key名称 = 备用网关\n"
        "\n"
        "sk-anonymous-0003\n"
    )
    entries = parse_key_entries(text, source="demo.txt")
    named = {e.name: e for e in entries if e.name}
    assert list(named) == ["主网关", "备用网关"], list(named)
    assert named["主网关"].base_url == "https://gw-a.example.com/v1", named["主网关"]
    assert named["主网关"].api_key == "sk-main-0001", named["主网关"]
    assert named["备用网关"].api_key == "sk-backup-0002", named["备用网关"]
    anonymous = [e for e in entries if not e.name]
    assert anonymous and anonymous[0].api_key == "sk-anonymous-0003", anonymous

    # 老写法（只有一行密钥）仍然能解析成无名条目
    plain = parse_key_entries("sk-only-0004\n")
    assert len(plain) == 1 and plain[0].api_key == "sk-only-0004" and plain[0].name == "", plain

    tmp = tempfile.mkdtemp(prefix="draftbench_entries_")
    path = os.path.join(tmp, "api_key.txt")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)

    assert key_name_options(path)[0] == NO_KEY_NAME, key_name_options(path)
    assert "主网关" in key_name_options(path), key_name_options(path)
    assert len([e for e in load_key_entries(path) if e.name]) == 2

    # 按名称选中后，接口地址与密钥都取该条目
    cfg = build_config("https://node.example.com/v1", key_file=path, key_name="主网关")
    assert cfg.base_url == "https://gw-a.example.com/v1", cfg.base_url
    assert cfg.api_key == "sk-main-0001", cfg.api_key
    assert "主网关" in cfg.api_key_source, cfg.api_key_source

    # 节点里填了密钥：密钥用节点的，接口地址仍按选中的条目走
    cfg = build_config("https://node.example.com/v1", api_key="sk-node-9999", key_file=path, key_name="备用网关")
    assert cfg.base_url == "https://gw-b.example.com/v1", cfg.base_url
    assert cfg.api_key == "sk-node-9999", cfg.api_key
    assert "备用网关" in cfg.api_key_source, cfg.api_key_source

    # 不选名称：沿用节点里的地址；密钥按文件里第一条
    cfg = build_config("https://node.example.com/v1", key_file=path, key_name=NO_KEY_NAME)
    assert cfg.base_url == "https://node.example.com/v1", cfg.base_url
    assert cfg.api_key == "sk-main-0001", cfg.api_key

    print("  [ok] 密钥条目（Key名称 + 接口地址 + 密钥）")


def check_media():
    import torch

    from comfy_draftbench.draftbench.media import (
        audio_to_wav_bytes,
        image_batch_to_data_uris,
        pil_to_tensor,
        sample_video_frames,
        tensor_to_pil,
        video_to_bytes,
    )

    img = torch.rand(2, 64, 48, 3)
    uris = image_batch_to_data_uris(img)
    assert len(uris) == 2 and uris[0].startswith("data:image/jpeg;base64,"), "多图编码失败"

    back = pil_to_tensor(tensor_to_pil(img[0]))
    assert back.shape == (1, 64, 48, 3), f"PIL 往返形状不符：{back.shape}"

    wav = audio_to_wav_bytes({"waveform": torch.rand(1, 2, 16000), "sample_rate": 16000})
    assert wav and wav[:4] == b"RIFF", "音频编码失败"

    # 造一段 12 帧的 mp4，验证抽帧与整段读取
    import av

    path = os.path.join(os.environ.get("TEMP", "."), "_draftbench_smoke.mp4")
    container = av.open(path, mode="w")
    stream = container.add_stream("libx264", rate=12)
    stream.width, stream.height, stream.pix_fmt = 64, 48, "yuv420p"
    import numpy as np

    for _ in range(12):
        frame = av.VideoFrame.from_ndarray(np.full((48, 64, 3), 128, dtype=np.uint8), format="rgb24")
        for packet in stream.encode(frame):
            container.mux(packet)
    container.mux(stream.encode())
    container.close()

    frames, duration = sample_video_frames(path, max_frames=4, max_side=64)
    assert len(frames) == 4, f"抽帧数量异常：{len(frames)}"
    assert 0.8 < duration < 1.3, f"时长解析异常：{duration}"
    assert len(video_to_bytes(path)) > 100, "整段读取失败"
    os.remove(path)
    print("  [ok] 图像 / 音频 / 视频编解码")


def check_parsing():
    from comfy_draftbench.draftbench.parsing import (
        extract_task_id,
        extract_status,
        extract_text,
        extract_url,
    )

    sora = {"id": "video_123", "status": "in_progress", "progress": 40}
    assert extract_task_id(sora) == "video_123"
    assert extract_status(sora) == "running"

    kling = {"code": 0, "data": {"task_id": "abc", "task_status": "succeed", "task_result": {"videos": [{"url": "https://cdn/a.mp4"}]}}}
    assert extract_task_id(kling) == "abc"
    assert extract_status(kling) == "succeeded"
    assert extract_url(kling) == "https://cdn/a.mp4"

    for raw, expected in (("processing", "running"), ("failed", "failed"), ("queued", "pending"), ("SUCCESS", "succeeded")):
        assert extract_status({"state": raw}) == expected, raw

    chat = {"choices": [{"message": {"content": [{"type": "text", "text": "你好"}, {"type": "text", "text": "世界"}]}}]}
    assert extract_text(chat) == "你好世界"
    print("  [ok] 多形态响应解析")


def check_sizing():
    from comfy_draftbench.draftbench.sizing import ASPECT_RATIOS, resolve_size, resolve_video_size

    cases = {
        ("1:1", 1.0): "1024x1024",
        ("16:9", 1.0): "1360x768",
        ("9:16", 1.0): "768x1360",
        ("4:3", 1.0): "1184x880",
        ("3:4", 1.0): "880x1184",
        ("21:9", 1.0): "1568x672",
        ("9:21", 1.0): "672x1568",
        ("1:1", 2.0): "2048x2048",
    }
    for (ratio, k), expected in cases.items():
        got = resolve_size(ratio, k)
        assert got == expected, f"{ratio} @ {k}K 期望 {expected}，实际 {got}"

    # 所有档位、多个分辨率下都必须能被 16 整除且不小于下限
    for ratio in ASPECT_RATIOS:
        for k in (0.5, 1.0, 1.5, 2.0):
            w, h = (int(v) for v in resolve_size(ratio, k).split("x"))
            assert w % 16 == 0 and h % 16 == 0, f"{ratio}@{k}K 未对齐 16：{w}x{h}"
            assert min(w, h) >= 256, f"{ratio}@{k}K 过小：{w}x{h}"
            # 实际比例与目标比例的偏差应在 5% 以内
            target = ASPECT_RATIOS[ratio][0] / ASPECT_RATIOS[ratio][1]
            actual = w / h
            assert abs(actual - target) / target < 0.05, f"{ratio}@{k}K 比例走形：{actual:.3f} vs {target:.3f}"

    # 旧工作流兼容：显式尺寸 / auto
    assert resolve_size("1024x1536") == "1024x1536"
    assert resolve_size("1024×1536") == "1024x1536"
    assert resolve_size("1000x1000") == "992x992"
    assert resolve_size("auto") == ""
    assert resolve_size("自定义", 1.0, "1280x720") == "1280x720"

    try:
        resolve_size("自定义", 1.0, "")
    except ValueError:
        pass
    else:
        raise AssertionError("自定义尺寸留空时未报错")

    # v1.5.12：宽高比优先——只有选「自定义」时宽 / 高才生效
    assert resolve_size("自定义", 1.0, "", 1000, 1000) == "992x992", "自定义时宽高需对齐 16"
    assert resolve_size("1:1", 1.0, "", 1280, 720) == "1024x1024", "选了 1:1 就别管自定义宽高"
    assert resolve_size("3:4", 1.0, "", 1280, 720) == "880x1184", "预设比例优先于自定义宽高"
    assert resolve_size("1:1", 1.0, "", 1280, 0) == "1024x1024", "只填宽也不该报错，按比例走"

    from comfy_draftbench.draftbench.sizing import ignored_custom

    assert ignored_custom("1:1", 1280, 720) != "", "非自定义比例下应给出忽略提示"
    assert ignored_custom("自定义", 1280, 720) == ""
    assert ignored_custom("1:1", 0, 0) == ""

    try:
        resolve_size("自定义", 1.0, "", 1280, 0)
    except ValueError:
        pass
    else:
        raise AssertionError("自定义比例下只填宽应报错")

    print("  [ok] 尺寸换算（宽高比优先，自定义宽高仅「自定义」生效）")

    # v1.5.11：图生图 JSON 形态——多张时 image 必须是数组，不能再塞 images 字段
    from comfy_draftbench.nodes.image_node import _json_image_payload

    one = _json_image_payload({"model": "m"}, ["data:a"])
    assert one["image"] == "data:a" and "images" not in one, one
    two = _json_image_payload({"model": "m"}, ["data:a", "data:b"])
    assert two["image"] == ["data:a", "data:b"] and "images" not in two, two
    split = _json_image_payload({"model": "m"}, ["data:a", "data:b"], "split")
    assert split["image"] == "data:a" and split["images"] == ["data:a", "data:b"], split
    print("  [ok] 图生图 JSON 形态（单图字符串 / 多图数组 / 双字段兜底）")

    # ---- 视频：按短边定档 ----
    video_cases = {
        ("16:9", "720p"): "1280x720",
        ("9:16", "720p"): "720x1280",
        ("1:1", "720p"): "720x720",
        ("16:9", "1080p"): "1920x1080",
        ("16:9", "2k"): "2560x1440",
        ("9:16", "2k"): "1440x2560",
        ("1:1", "2k"): "1440x1440",
        ("21:9", "2k"): "3360x1440",
        ("16:9", "4k"): "3840x2160",
        ("9:16", "480p"): "480x854",
        ("21:9", "1080p"): "2520x1080",
    }
    for (aspect, res), expected in video_cases.items():
        got = resolve_video_size(aspect, res)
        assert got == expected, f"{aspect}@{res} 期望 {expected}，实际 {got}"

    assert resolve_video_size("16:9", "1280x720") == "1280x720", "旧工作流里存的像素值应原样兼容"
    # v1.5.12：宽高比优先，自定义宽高只在「自定义」下生效
    assert resolve_video_size("自定义", "720p", "", 1007, 1007) == "1008x1008", "自定义时取偶数边长"
    assert resolve_video_size("自定义", "720p", "1000x1000") == "1000x1000", "自定义时沿用旧文本值"
    assert resolve_video_size("16:9", "720p", "", 1007, 1007) == "1280x720", "选了 16:9 就忽略自定义宽高"
    assert resolve_video_size("9:16", "720p", "1000x1000") == "720x1280", "预设比例优先于旧自定义值"
    assert ignored_custom("9:16", 1007, 1007) != ""
    try:
        resolve_video_size("自定义", "720p", "")
    except ValueError:
        pass
    else:
        raise AssertionError("视频选自定义但没填像素时未报错")

    print("  [ok] 视频尺寸换算（宽高比优先 + 偶数边长 + 旧值兼容）")


def check_multi_image(pkg):
    """动态接入点合并：image + image_2/3 …，尺寸不同要能归一。"""
    import torch

    cls = pkg.NODE_CLASS_MAPPINGS["DraftbenchImage"]
    a = torch.rand(1, 32, 32, 3)
    b = torch.rand(1, 64, 48, 3)  # 尺寸不同，应被缩放到 a
    c = torch.rand(1, 32, 32, 3)

    merged = cls._merge_reference_images(a, {"image_3": c, "image_2": b})
    assert tuple(merged.shape) == (3, 32, 32, 3), f"合并结果异常：{merged.shape}"

    only_extra = cls._merge_reference_images(None, {"image_2": c})
    assert tuple(only_extra.shape) == (1, 32, 32, 3), "首路未连接时应只取动态接入点"

    assert cls._merge_reference_images(None, {}) is None, "无输入时应返回 None"
    # 未声明的非 image 键必须被忽略
    assert cls._merge_reference_images(None, {"foo": c}) is None
    print("  [ok] 多图像输入合并（序号排序 / 尺寸归一 / 空值处理）")


def check_prompt_node(pkg):
    """@ 素材：编号、内联文本、悬空引用、图像合并顺序。"""
    import torch

    node = pkg.NODE_CLASS_MAPPINGS["DraftbenchPrompt"]()
    a = torch.rand(1, 32, 32, 3)
    b = torch.rand(1, 32, 32, 3)  # 同一路 batch 里的第二张

    prompt = "@图1 的衣服，@图2 的背景，节奏参考@视频1，配乐参考@音频1，风格：@文本1，起手接@首帧"
    resolved, images, report, manifest, first_frame, last_frame, *slots = node.compose(
        prompt,
        strict=False,
        text="冷色调",
        image=torch.cat([a, b], dim=0),
        video="fake-video",
        audio="fake-audio",
        first_frame=a,
    )
    assert "冷色调" in resolved, resolved
    assert "@图1" in resolved and "@图2" in resolved, resolved
    assert "@视频1" in resolved and "@音频1" in resolved, resolved
    assert "@首帧" in resolved, resolved
    assert tuple(images.shape) == (2, 32, 32, 3), f"图像应按 @ 顺序合并成 batch：{images.shape}"
    assert tuple(first_frame.shape) == (1, 32, 32, 3), f"首帧应透传：{first_frame.shape}"
    assert tuple(last_frame.shape)[0] == 0, f"没接尾帧时应该是空 batch：{last_frame.shape}"
    assert "图 2" in report and "视频 1" in report, report
    assert '"missing": []' in manifest, manifest

    # 图1 / 图2 单独透传：与 @图N 一一对应，一张一个 batch
    assert len(slots) == 4, f"应有 4 个图N 输出口，实际 {len(slots)}"
    assert tuple(slots[0].shape) == (1, 32, 32, 3), f"图1 应是单独一张：{slots[0].shape}"
    assert tuple(slots[1].shape) == (1, 32, 32, 3), f"图2 应是单独一张：{slots[1].shape}"
    assert torch.equal(slots[0], a), "图1 必须对应第一张图"
    assert torch.equal(slots[1], b), "图2 必须对应第二张图"
    assert tuple(slots[2].shape)[0] == 0 and tuple(slots[3].shape)[0] == 0, "空槽应是空 batch"

    # 悬空引用：宽松模式保留原文，严格模式报错
    resolved, images, report, _, _, _, *slots = node.compose("@图1 和 @图9", strict=False, image=a)
    assert "@图9" in resolved and "没有对应素材" in report, report
    try:
        node.compose("@图9", strict=True, image=a)
    except ValueError as exc:
        assert "@图9" in str(exc), str(exc)
    else:
        raise AssertionError("严格模式下悬空引用未报错")

    # 首尾帧悬空同样要能被发现
    resolved, _, report, _, _, _, *slots = node.compose("@尾帧 收一下", strict=False, image=a)
    assert "@尾帧" in resolved and "没有对应素材" in report, report

    # 完全没有素材时不应崩溃
    resolved, images, report, _, _, _, *slots = node.compose("纯文本提示词")
    assert resolved == "纯文本提示词" and images is None, resolved
    assert "没有接入任何素材" in report, report

    # 文本接点没写占位符：按接点顺序自动追加到末尾
    resolved, _, report, manifest, _, _, *slots = node.compose(
        "开头一段", text="追加一", text_2="追加二"
    )
    assert resolved == "开头一段\n追加一\n追加二", repr(resolved)
    assert "文本拼接" in report and "@文本2" in report, report
    assert '"text_appended": ["@文本1", "@文本2"]' in manifest, manifest

    # 写了占位符的那段内联，没写的那段追加到末尾
    resolved, _, report, manifest, _, _, *slots = node.compose(
        "风格：@文本1", text="冷色调", text_2="镜头缓慢推近"
    )
    assert resolved == "风格：冷色调\n镜头缓慢推近", repr(resolved)
    assert '"text_appended": ["@文本2"]' in manifest, manifest
    assert "未引用：@文本1" not in report, report

    # v2.5.0 多路提示词拼接（v2.7.0 起按「提示词框数量」取前 N 段），空段跳过
    resolved, _, report, manifest, _, _, *slots = node.compose(
        "@图1 主体",
        image=a,
        prompt_count=3,
        prompt_in="背景：纯白",
        prompt_in_2="   ",
        prompt_in_3="光线：柔光",
    )
    assert resolved == "@图1 主体\n背景：纯白\n光线：柔光", repr(resolved)
    assert "提示词拼接：主框 + 2 段补充提示词（共 3 个框）" in report, report
    assert '"prompt_parts": 3' in manifest, manifest

    # 主框留空时只用接点内容
    resolved, *_ = node.compose("", prompt_in="只有接点")
    assert resolved == "只有接点", repr(resolved)

    # v2.5.1 RGBA（宫格 / 排版合成输出）和 RGB 混接：合批前要统一成 3 通道，不能直接 cat
    rgba = torch.cat([torch.rand(1, 32, 32, 3), torch.ones(1, 32, 32, 1)], dim=-1)
    assert rgba.shape[-1] == 4
    resolved, images, report, *_ = node.compose("@图2 的构图", image=rgba, image_2=a)
    assert tuple(images.shape) == (2, 32, 32, 3), f"混接后应统一成 3 通道：{images.shape}"
    assert "@图2" in resolved, resolved

    # v2.6.0 提示词框可打字；v2.7.0 由「提示词框数量」(0–10) 决定取前几段
    optional = node.INPUT_TYPES()["optional"]
    for name in ("prompt_count", "prompt_in", "prompt_in_2", "prompt_in_10"):
        assert name in optional, f"缺少输入 {name}"
    spec = optional["prompt_count"][1]
    assert spec["min"] == 0 and spec["max"] == 10 and spec["default"] == 2, spec

    boxes = dict(prompt_in="框一", prompt_in_2="框二", prompt_in_3="框三", prompt_in_4="框四")
    # 默认 2 个框：框三 / 框四 不参与拼接
    resolved, *_ = node.compose("主框", **boxes)
    assert resolved.split("\n") == ["主框", "框一", "框二"], repr(resolved)
    # 数量调到 4，四段都进来
    resolved, *_ = node.compose("主框", prompt_count=4, **boxes)
    assert resolved.split("\n") == ["主框", "框一", "框二", "框三", "框四"], repr(resolved)
    # 数量调到 1，只用第一个框
    resolved, *_ = node.compose("主框", prompt_count=1, **boxes)
    assert resolved.split("\n") == ["主框", "框一"], repr(resolved)
    # 数量调到 0：一个补充框都不拼，只听主框
    resolved, *_ = node.compose("主框", prompt_count=0, **boxes)
    assert resolved == "主框", repr(resolved)
    # 空框不占段
    resolved, *_ = node.compose("主框", prompt_in="", prompt_in_2="框二")
    assert resolved == "主框\n框二", repr(resolved)

    print("  [ok] 提示词节点（@ 编号 / 文本内联 / 悬空引用 / 图像合并 / 首尾帧透传）")


def check_preview_node(pkg):
    """预览节点：写缓存、断开输入后继续输出、开关关闭即空。"""
    import tempfile

    import torch

    from comfy_draftbench.draftbench import preview_cache as pv

    # 缓存写到临时目录，别污染真实安装
    tmp_state = tempfile.mkdtemp(prefix="draftbench_preview_")
    pv.state_dir = lambda: tmp_state
    node = pkg.NODE_CLASS_MAPPINGS["DraftbenchPreview"]()
    assert getattr(pkg.NODE_CLASS_MAPPINGS["DraftbenchPreview"], "OUTPUT_NODE", False) is True, (
        "预览节点必须声明 OUTPUT_NODE，否则「只接预览不接保存」的工作流会报「提示无输出」"
    )
    key = "smoke_preview"

    text = "一段要暂存的文案"
    img = torch.rand(2, 32, 32, 3)

    # 第一次：两路都有输入 → 写缓存并输出
    out = node.cache(keep_last=True, text=text, image=img, unique_id=key)
    r_text, r_img, r_status = out["result"]
    assert r_text == text, r_text
    assert tuple(r_img.shape) == (2, 32, 32, 3), r_img.shape
    assert "已缓存" in r_status, r_status

    # 面板数据要落盘并能回读：刷新页面后靠它把上次内容显示回来
    from comfy_draftbench.draftbench.preview_api import preview_state

    saved = pv.load_ui(key)
    assert saved and saved.get("text") == [text], saved
    state = preview_state(key)
    assert state["text"] == text, state
    assert state["status"].startswith("已缓存"), state
    empty = preview_state("")
    assert empty == {"text": "", "status": "", "images": []}, empty

    # 第二次：输入全断 → 应当照样输出上次的内容
    out = node.cache(keep_last=True, unique_id=key)
    r_text, r_img, r_status = out["result"]
    assert r_text == text, f"断输入后应继续输出缓存文本：{r_text!r}"
    assert tuple(r_img.shape) == (2, 32, 32, 3), f"断输入后应继续输出缓存图像：{r_img.shape}"
    assert "缓存" in r_status, r_status

    # 只来文本时，图像仍需保留
    out = node.cache(keep_last=True, text="新文案", unique_id=key)
    r_text, r_img, _ = out["result"]
    assert r_text == "新文案" and tuple(r_img.shape) == (2, 32, 32, 3), (r_text, r_img.shape)

    # 关掉开关：不碰缓存，没输入就是空
    out = node.cache(keep_last=False, unique_id=key)
    r_text, r_img, r_status = out["result"]
    assert r_text == "" and int(r_img.shape[0]) == 0, (r_text, r_img.shape)
    assert "未开启保留" in r_status, r_status

    # 清空：缓存被删掉，之后再跑也是空
    out = node.cache(clear_cache=True, unique_id=key)
    assert out["result"][0] == "" and out["ui"].get("draftbench_clear"), out
    out = node.cache(keep_last=True, unique_id=key)
    assert out["result"][0] == "" and int(out["result"][1].shape[0]) == 0, out["result"]

    # 换个节点 id 不该串内容
    out = node.cache(keep_last=True, text="另一个节点", unique_id="smoke_preview_2")
    assert out["result"][0] == "另一个节点"
    out = node.cache(keep_last=True, unique_id=key)
    assert out["result"][0] == "", "缓存必须按节点隔离"

    print("  [ok] 预览节点（写缓存 / 断输入续输出 / 开关 / 清空 / 按节点隔离 / 面板回读）")


def check_mentions(pkg):
    """提示词里的 @ 引用：规范化、编号校验、首尾帧。"""
    from comfy_draftbench.draftbench.mentions import resolve

    text, used, missing = resolve(
        "@image2 的衣服配 @图片1 的背景，跟上 @视频1 的节奏，@首帧 起手，@尾帧 收",
        {"图": 2, "视频": 1, "首帧": 1, "尾帧": 1},
    )
    assert "@图1" in text and "@图2" in text, text
    assert "@image2" not in text and "@图片1" not in text, text
    assert used == ["@图2", "@图1", "@视频1", "@首帧", "@尾帧"], used
    assert missing == [], missing

    # 超出实际接入数量的引用：不吞掉，原样保留并点名
    text, used, missing = resolve("@图1 和 @图9", {"图": 1})
    assert "@图9" in text and missing == ["@图9"], (text, missing)

    # 严格模式直接抛错
    try:
        resolve("@图9", {"图": 1}, strict=True)
    except ValueError as exc:
        assert "@图9" in str(exc), str(exc)
    else:
        raise AssertionError("严格模式下悬空引用未报错")

    print("  [ok] 提示词 @ 引用（别名规范化 / 编号校验 / 首尾帧）")


def check_design_export(pkg):
    """PSD / AI 导出：文件头与透明通道是否写对。"""
    import tempfile

    import numpy as np
    from PIL import Image

    from comfy_draftbench.draftbench.design_export import write_ai, write_psd

    width, height = 8, 6
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[..., :3] = 128
    rgba[..., 3] = 0
    rgba[0, 0, 3] = 255  # 留一个不透明像素，确保 alpha 有变化
    pil = Image.fromarray(rgba, mode="RGBA")

    with tempfile.TemporaryDirectory() as tmp:
        psd_path = os.path.join(tmp, "t.psd")
        write_psd(psd_path, pil)
        with open(psd_path, "rb") as fh:
            data = fh.read()
        assert data[:4] == b"8BPS" and data[4:6] == b"\x00\x01", "PSD 文件头不对"
        assert int.from_bytes(data[12:14], "big") == 4, "PSD 通道数应为 4"
        assert int.from_bytes(data[14:18], "big") == height, "PSD 高度不对"
        assert int.from_bytes(data[18:22], "big") == width, "PSD 宽度不对"
        assert len(data) > 8 * width * height, "PSD 数据量不足（图层 + 合并图像都没写全）"

        # 用 Pillow 回读，确认是真能被解析的 PSD（不是只有文件头对）
        back = Image.open(psd_path)
        assert back.size == (width, height), back.size
        assert back.mode == "RGBA", back.mode
        assert back.convert("RGBA").getpixel((1, 1))[3] == 0, "透明像素丢了"
        assert back.convert("RGBA").getpixel((0, 0))[3] == 255, "不透明像素丢了"
        back.close()  # Windows 下不关句柄，临时目录删不掉

        ai_path = os.path.join(tmp, "t.ai")
        write_ai(ai_path, pil)
        with open(ai_path, "rb") as fh:
            ai = fh.read()
        assert ai[:8] == b"%PDF-1.4", "AI 应是 PDF 兼容格式"
        assert b"/SMask 6 0 R" in ai, "AI 缺少透明蒙版引用"
        assert ai.rstrip().endswith(b"%%EOF"), "AI 的 PDF 结尾不完整"
        start = int(ai.rsplit(b"startxref", 1)[1].split()[0])
        assert ai[start:start + 4] == b"xref", "PDF xref 偏移不对"

    # 带 alpha 的 PNG → IMAGE + MASK
    from comfy_draftbench.draftbench.media import bytes_to_tensor_with_mask, tensor_with_mask_to_pil

    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    tensor, mask = bytes_to_tensor_with_mask(buf.getvalue())
    assert tensor.shape == (1, height, width, 3), tensor.shape
    assert mask is not None and float(mask.min()) == 0.0, "透明通道没取出来"
    back = tensor_with_mask_to_pil(tensor[0], mask)
    assert back.mode == "RGBA" and back.getpixel((1, 1))[3] == 0, "透明通道没写回去"
    print("  [ok] 设计稿导出（PSD 单图层 + AI PDF 兼容 + 透明通道往返）")


def check_download_route(pkg):
    """下载路由：路径解析必须锁死在 output 目录内，下载头要是 attachment。"""
    import tempfile

    from comfy_draftbench.draftbench import download as dl

    with tempfile.TemporaryDirectory() as tmp:
        folder = os.path.join(tmp, "draftbench")
        os.makedirs(folder, exist_ok=True)
        target = os.path.join(folder, "design_x.psd")
        with open(target, "wb") as fh:
            fh.write(b"8BPS" + b"\x00" * 64)

        original = dl.folder_paths

        class _FakePaths:
            def get_output_directory(self):
                return tmp

        dl.folder_paths = _FakePaths()
        try:
            assert dl.resolve_output_file("design_x.psd", "draftbench") == os.path.abspath(target)

            for bad_name in ("../design_x.psd", "draftbench/design_x.psd", "..", ""):
                try:
                    dl.resolve_output_file(bad_name, "draftbench")
                except ValueError:
                    pass
                else:
                    raise AssertionError(f"文件名 {bad_name!r} 竟然放过了")

            for bad_sub in ("..", "../../", "draftbench/.."):
                try:
                    dl.resolve_output_file("design_x.psd", bad_sub)
                except ValueError:
                    pass
                else:
                    raise AssertionError(f"子目录 {bad_sub!r} 竟然放过了")

            try:
                dl.resolve_output_file("nope.psd", "draftbench")
            except ValueError as exc:
                assert "不存在" in str(exc), str(exc)
            else:
                raise AssertionError("不存在的文件没报错")

            try:
                dl.resolve_output_file("design_x.psd", "", "temp")
            except ValueError:
                pass
            else:
                raise AssertionError("非 output 目录竟然允许")

            entries = dl.download_entries([target], "draftbench", "psd")
            assert entries[0]["filename"] == "design_x.psd" and entries[0]["format"] == "psd", entries
            assert entries[0]["size_mb"] >= 0, entries
        finally:
            dl.folder_paths = original

    disp = dl.content_disposition(r"C:\x\设计 稿.psd")
    assert disp.startswith("attachment;"), disp
    assert 'filename="' in disp, disp
    assert "filename*=UTF-8''" in disp, disp
    assert disp.count('"') == 2, disp
    print("  [ok] 下载路由（output 目录锁死 / 越界拦截 / attachment 头）")


def check_long_image(pkg):
    """长图拼接：找缝、切格、竖拼、兜底等分。"""
    import numpy as np
    import torch
    from PIL import Image

    from comfy_draftbench.draftbench.longimage import (
        parse_order,
        plan_cuts,
        split_panels,
        stack_panels,
    )
    from comfy_draftbench.draftbench.media import pil_to_tensor

    panel_w, panel_h, gap = 60, 120, 4
    colors = [(220, 60, 60), (60, 140, 220), (80, 180, 120), (240, 200, 80)]
    width = len(colors) * panel_w + (len(colors) - 1) * gap
    arr = np.full((panel_h, width, 3), 255, dtype=np.uint8)
    for i, color in enumerate(colors):
        x0 = i * (panel_w + gap)
        arr[:, x0:x0 + panel_w] = color
    # 顶部横贯一条标题条（模拟被截断的 banner）→ 缝不再是 100% 纯白，考验放宽阈值
    arr[:6, :] = (200, 30, 40)
    img = Image.fromarray(arr, mode="RGB")

    cuts = plan_cuts(img, 4)
    assert len(cuts) == 3, cuts
    assert all(c["detected"] for c in cuts), f"三条缝应全部识别到：{cuts}"

    panels = split_panels(img, cuts)
    assert len(panels) == 4, [p.size for p in panels]
    for i, panel in enumerate(panels):
        assert panel.size == (panel_w, panel_h), (i, panel.size)
        assert panel.getpixel((panel_w // 2, panel_h // 2)) == colors[i], f"第 {i + 1} 格颜色串了"

    long_img = stack_panels(panels, 0, 0)
    assert long_img.size == (panel_w, panel_h * 4), long_img.size
    assert long_img.getpixel((30, 10)) == colors[0]
    assert long_img.getpixel((30, panel_h * 3 + 10)) == colors[3]

    rev = stack_panels(panels, 0, 0, parse_order("从右到左"))
    assert rev.getpixel((30, 10)) == colors[3], "反向拼接没生效"

    wide = stack_panels(panels, 120, 6)
    assert wide.size == (120, panel_h * 2 * 4 + 6 * 3), wide.size

    # 没有缝的图 → 按等分兜底，而不是报错或切歪
    solid = np.zeros((40, 240, 3), dtype=np.uint8)
    for i, color in enumerate(colors):
        solid[:, i * 60:(i + 1) * 60] = color
    cuts2 = plan_cuts(Image.fromarray(solid, mode="RGB"), 4)
    assert len(cuts2) == 3 and not any(c["detected"] for c in cuts2), cuts2
    assert [c["start"] for c in cuts2] == [60, 120, 180], cuts2

    # 节点本体：单张 4 连图 → 一张长图
    node = pkg.NODE_CLASS_MAPPINGS["DraftbenchLongImage"]()
    out = node.compose(pil_to_tensor(img), columns=4, save=False)
    long_tensor, info = out["result"]
    assert tuple(long_tensor.shape) == (1, panel_h * 4, panel_w, 3), long_tensor.shape
    assert "4 格" in info, info

    # 批次 + 列数 1 → 就是「多张竖拼」
    batch = torch.cat([pil_to_tensor(img), pil_to_tensor(img)], dim=0)
    out2 = node.compose(batch, columns=1, save=False)
    assert tuple(out2["result"][0].shape) == (1, panel_h * 2, width, 3), out2["result"][0].shape
    print("  [ok] 长图拼接（找缝 / 切格 / 竖拼 / 反向 / 等分兜底 / 批次竖拼）")


def check_layout_node(pkg):
    """版式框：画布框 → <bbox> 提示词 / 等大标记图 / 坐标 JSON；也能吃原生 bboxes。"""
    import torch

    from comfy_draftbench.draftbench import layout as lay

    node = pkg.NODE_CLASS_MAPPINGS["DraftbenchLayout"]()
    schema = pkg.NODE_CLASS_MAPPINGS["DraftbenchLayout"].INPUT_TYPES()
    assert "editor_state" in schema["required"], schema["required"]
    assert schema["required"]["editor_state"][0] == "BOUNDING_BOXES", schema["required"]["editor_state"]

    # 1024x1024 画布上画两个框：一个 obj，一个 text
    editor_state = [
        {"x": 0, "y": 0, "width": 1024, "height": 512,
         "metadata": {"type": "obj", "desc": "主视觉", "palette": ["#3b82f6"]}},
        {"x": 64, "y": 576, "width": 384, "height": 128,
         "metadata": {"type": "text", "text": "限时 5 折", "desc": "标题", "palette": []}},
    ]
    out = node.build(
        editor_state=editor_state,
        width=1024,
        height=1024,
        prompt_prefix="电商详情页首屏",
        coord_mode=lay.COORD_NORM,
    )
    prompt, markup, mask, layout_text, preview = out["result"][:5]
    # 末路输出宽高比，直接接图像节点的「宽高比」
    assert out["result"][6] == "1:1", out["result"][6]

    assert prompt.startswith("电商详情页首屏"), prompt
    assert prompt.count("<bbox>") == 2, prompt
    # 归一化口径下坐标必须落在 0~999
    import re

    for nums in re.findall(r"<bbox>([^<]+)</bbox>", prompt):
        values = [int(v) for v in nums.split()]
        assert len(values) == 4 and all(0 <= v <= 999 for v in values), nums
    assert "限时 5 折" in prompt and "主视觉" in prompt, prompt
    # 第一个框占满上半屏：x1,y1=0，x2=999，y2≈499
    first = [int(v) for v in re.findall(r"<bbox>([^<]+)</bbox>", prompt)[0].split()]
    assert first[0] == 0 and first[1] == 0 and first[2] == 999, first
    assert 490 <= first[3] <= 500, first

    # 标记图与原图等大、框内不透明、框外全透明
    assert tuple(markup.shape) == (1, 1024, 1024, 3), markup.shape
    assert tuple(mask.shape) == (1024, 1024), mask.shape
    assert float(mask.max()) > 0.9, "框内应当是实心（非透明 = 可编辑区域）"
    assert float(mask[0, 0]) > 0.9, "框内左上角应当非透明"
    assert float(mask[1000, 1000]) < 0.01, "框外必须完全透明"
    assert tuple(preview.shape) == (1, 1024, 1024, 3), preview.shape

    # 绝对像素口径：坐标按标记图尺寸算
    px_prompt = node.build(
        editor_state=editor_state, width=1024, height=1024, coord_mode=lay.COORD_PIXEL
    )["result"][0]
    px_first = [int(v) for v in re.findall(r"<bbox>([^<]+)</bbox>", px_prompt)[0].split()]
    assert px_first == [0, 0, 1024, 512], px_first

    # layout JSON：两个框，像素与归一化坐标都在
    import json

    data = json.loads(layout_text)
    assert data["width"] == 1024 and len(data["boxes"]) == 2, data
    assert data["boxes"][1]["text"] == "限时 5 折", data["boxes"][1]
    assert data["boxes"][1]["bbox_px"] == [64, 576, 448, 704], data["boxes"][1]

    # v2.10.1：画布由「宽高比 + 分辨率」定形；接底图时底图按比例填满裁切，不再反过来改画布
    dark = torch.zeros(1, 640, 480, 3)  # 3:4 竖图，和 9:16 画布比例不同
    out = node.build(
        editor_state=editor_state, width=1024, height=1024,
        size="9:16", resolution=1.0, background=dark,
    )
    markup = out["result"][1]
    mask = out["result"][2]
    layout_text = out["result"][3]
    images_out = out["result"][5]
    assert out["result"][6] == "9:16", out["result"][6]
    # 9:16 @1K = 768x1360（与图像节点同一套换算）
    assert tuple(markup.shape) == (1, 1360, 768, 3), markup.shape
    assert tuple(mask.shape) == (1360, 768), mask.shape
    assert json.loads(layout_text)["width"] == 768, layout_text[:120]
    assert tuple(images_out.shape) == (1, 1360, 768, 3), images_out.shape

    # 底图必须一起透传，并且排在 batch 第 1 张（@图1 = 底图）；素材顺延并统一到画布尺寸
    ref = torch.ones(1, 200, 320, 3)
    mixed = node.build(
        editor_state=editor_state, size="9:16", background=dark, image=ref
    )["result"][5]
    assert tuple(mixed.shape) == (2, 1360, 768, 3), mixed.shape
    assert float(mixed[0].mean()) < 0.02, "第 1 张必须是底图"
    assert float(mixed[1].mean()) > 0.98, "素材应顺延到第 2 张"

    # 只接底图、没接素材：透传 1 张，不报错
    only_bg = node.build(editor_state=editor_state, size="9:16", background=dark)["result"][5]
    assert tuple(only_bg.shape) == (1, 1360, 768, 3), only_bg.shape

    # 素材与画布尺寸不同（实机 1920 vs 2304）：按画布尺寸缩放后拼接，不能报错
    odd = torch.rand(1, 200, 320, 3)
    mixed = node.build(
        editor_state=editor_state, size="9:16", background=dark, image=odd, image_2=odd
    )["result"][5]
    assert tuple(mixed.shape) == (3, 1360, 768, 3), mixed.shape

    # 纯翻译：喂原生节点的 bboxes（像素）与 elements（0~999 [ymin,xmin,ymax,xmax]）
    native = [[{"x": 0, "y": 0, "width": 512, "height": 512, "metadata": {"type": "obj", "desc": "左"}}]]
    assert "<bbox>" in node.build(editor_state=[], width=1024, height=1024, bboxes=native)["result"][0]
    elements = [{"type": "obj", "bbox": [0, 0, 500, 500], "desc": "右下"}]
    el_prompt = node.build(editor_state=[], width=1024, height=1024, bboxes=elements)["result"][0]
    assert "<bbox>0 0 500 500</bbox>" in el_prompt, el_prompt

    # 一个框都没有：不报错，提示词空、标记图全透明
    empty = node.build(editor_state=[], width=1024, height=1024)["result"]
    assert empty[0] == "" and float(empty[2].max()) == 0.0, empty[0]

    # v2.12.0「图片适配」：裁剪 / 拉伸 / 留白 三种摆放方式
    half = torch.zeros(1, 640, 480, 3)
    half[:, :128, :, 0] = 1.0   # 上 1/5 红
    half[:, 128:, :, 2] = 1.0   # 下 4/5 蓝
    crop_mode = node.build(editor_state=editor_state, size="16:9", background=half, bg_fit="裁剪")["result"][5]
    stretch_mode = node.build(editor_state=editor_state, size="16:9", background=half, bg_fit="拉伸")["result"][5]
    letter_mode = node.build(editor_state=editor_state, size="16:9", background=half, bg_fit="留白")["result"][5]
    for name, img in (("裁剪", crop_mode), ("拉伸", stretch_mode), ("留白", letter_mode)):
        assert tuple(img.shape) == (1, 768, 1360, 3), f"{name} 输出尺寸不对：{img.shape}"
    # 拉伸：整张图都在，顶行是红、底行是蓝
    assert float(stretch_mode[0, 0, :, 0].mean()) > 0.9, "拉伸后顶行应当还是原图顶部的红"
    assert float(stretch_mode[0, -1, :, 2].mean()) > 0.9, "拉伸后底行应当还是原图底部的蓝"
    # 裁剪：等比填满后居中裁切，顶部那条红被裁掉了，但整张铺满、没有黑边
    assert float(crop_mode[0, :, :, 0].max()) < 0.05, "裁剪模式不该保留原图最上面的红（那是被裁掉的部分）"
    assert float(crop_mode[0, :, :, 2].min()) > 0.5, "裁剪模式必须铺满画布、不留白（整张都是原图的蓝）"
    # 留白：等比例缩放居中，左右留黑边，画面本身不变形
    assert float(letter_mode[0, 0, 0].max()) < 0.05 and float(letter_mode[0, 0, -1].max()) < 0.05, "留白模式两侧应当是黑边"
    assert float(letter_mode[0, 0, 680, 0]) > 0.5, "留白模式下画面顶部应当还是原图（红）"
    # 素材也走同一套适配：留白模式下素材不会变形
    ref_wide = torch.ones(1, 100, 400, 3)
    pair = node.build(editor_state=editor_state, size="16:9", background=half, image=ref_wide, bg_fit="留白")["result"][5]
    assert tuple(pair.shape) == (2, 768, 1360, 3), pair.shape

    print("  [ok] 版式框（归一化 / 像素口径 / 标记图透明度 / JSON / 底图对齐 / 原生 bboxes 兼容 / 图片适配三档）")


def check_layout_mentions(pkg):
    """v1.9.0 版式框接素材：@图N 规范化 + 素材从 images 原样透传。"""
    import torch

    cls = pkg.NODE_CLASS_MAPPINGS["DraftbenchLayout"]
    node = cls()
    schema = cls.INPUT_TYPES()
    assert "image" in schema.get("optional", {}), "版式框要能接素材图"
    # v2.15.0：输出名统一中文，按槽位号断言（名字变了但顺序不许动）
    assert cls.RETURN_NAMES[5] == "素材透传" and cls.RETURN_TYPES[5] == "IMAGE", cls.RETURN_TYPES
    # v2.10.1：末尾是「宽高比」，接给图像节点
    assert cls.RETURN_NAMES[-1] == "宽高比" and cls.RETURN_TYPES[-1] == "STRING", cls.RETURN_TYPES
    assert "size" in schema.get("optional", {}) and "resolution" in schema.get("optional", {}), schema["optional"].keys()

    boxes = [{"x": 0, "y": 0, "width": 512, "height": 512, "metadata": {"type": "obj", "desc": "主视觉"}}]
    logo = torch.ones(1, 64, 64, 3)
    badge = torch.zeros(1, 32, 48, 3)

    out = node.build(
        editor_state=boxes,
        width=1024,
        height=1024,
        prompt_prefix="把 @image1 这个 logo 放左上，@图2 摆右下",
        image=logo,
        image_2=badge,
    )
    prompt, _, _, _, _, images = out["result"][:6]
    assert "@图1" in prompt and "@image1" not in prompt, prompt
    assert "@图2" in prompt, prompt
    assert "<bbox>" in prompt, prompt
    assert tuple(images.shape) == (2, 64, 64, 3), f"两路素材应当合并成 batch：{images.shape}"

    # 只有一张时，@图2 属于悬空引用：保留原文（后端会打日志），不静默删
    one = node.build(editor_state=boxes, width=1024, height=1024, prompt_prefix="@图1 与 @图2", image=logo)
    p1 = one["result"][0]
    assert "@图1" in p1 and "@图2" in p1, p1

    # 没接素材：images 输出 None（下游按「没有参考图」处理），提示词原样不动
    none = node.build(editor_state=boxes, width=1024, height=1024, prompt_prefix="只有文字，没有引用")
    assert none["result"][5] is None, none["result"][5]
    assert "只有文字" in none["result"][0]

    print("  [ok] 版式框素材（@图N 规范化 / 多路合并 / 素材透传 / 无素材兜底）")


def check_composite_node(pkg):
    """排版合成：按 layout 坐标把素材贴到底图上，cover / contain / 内边距 / 圆角 / 指定框号。"""
    import json

    import torch

    from comfy_draftbench.draftbench import composite as comp

    node = pkg.NODE_CLASS_MAPPINGS["DraftbenchComposite"]()
    schema = pkg.NODE_CLASS_MAPPINGS["DraftbenchComposite"].INPUT_TYPES()
    assert "base" in schema["required"] and "layout" in schema["required"], schema["required"]

    # 画布 1000x1000，框1 = 左上 200x200，框2 = 右下 100x100
    layout = json.dumps(
        {
            "width": 1000,
            "height": 1000,
            "boxes": [
                {"index": 1, "type": "obj", "bbox_px": [0, 0, 200, 200], "desc": "logo"},
                {"index": 2, "type": "text", "bbox_px": [900, 900, 1000, 1000], "text": "标题"},
            ],
        },
        ensure_ascii=False,
    )

    # 底图 500x500（画布的一半）：坐标应当按 0.5 折算
    base = torch.zeros(1, 500, 500, 3)
    logo = torch.ones(1, 64, 64, 3)  # 纯白素材

    out = node.compose(base=base, layout=layout, image=logo, save=False)
    image, info, layers_json = out["result"]
    assert tuple(image.shape) == (1, 500, 500, 3), image.shape
    px = image[0]
    # 框1 折算后 = (0,0)-(100,100)：必须是白（贴上了）
    assert float(px[50, 50, 0]) > 0.9, "框1 应当被素材铺满"
    # 框2 是文字框，默认按顺序只贴第一个框 → 右下仍为黑
    assert float(px[480, 480, 0]) < 0.1, "第二个框不该被贴"
    assert "贴了 1 张" in info, info

    # 指定框号：把素材贴到框2（右下 100x100 → 50x50 像素）
    out2 = node.compose(base=base, layout=layout, image=logo, box_slots="2", save=False)
    px2 = out2["result"][0][0]
    assert float(px2[480, 480, 0]) > 0.9, "指定框2 后右下应当有素材"
    assert float(px2[50, 50, 0]) < 0.1, "框1 这次不该被贴"

    # cover 铺满 + 内边距：把框缩到 20x20（画布 1000 → 底图 500，框1 100px，内边距 40 → 20px）
    out3 = node.compose(base=base, layout=layout, image=logo, padding=40, save=False)
    px3 = out3["result"][0][0]
    assert float(px3[50, 50, 0]) > 0.9, "中心仍然铺满"
    assert float(px3[5, 5, 0]) < 0.1, "内边距区应当是原底图（黑）"

    # contain：80x20 的横条放进 100x100 框 → 等比缩到 100x25，上下留透明
    wide = torch_to_pil(torch.ones(1, 20, 80, 3))
    tile = comp.place(wide, 100, 100, comp.FIT_CONTAIN, comp.ALIGN_CENTER, 0)
    alpha = tile.getchannel("A")
    assert alpha.getpixel((50, 50)) > 200, "居中位置应当有像素"
    assert alpha.getpixel((50, 2)) == 0, "contain 留白处必须透明"

    # cover：同一条横条铺满 100x100 → 缩到 400x100 后裁中段，四角都实心
    cover = comp.place(wide, 100, 100, comp.FIT_COVER, comp.ALIGN_CENTER, 0)
    ca = cover.getchannel("A")
    assert ca.getpixel((0, 0)) == 255 and ca.getpixel((99, 99)) == 255, "cover 必须铺满整个框"

    # 圆角：半径 20 时四角必须透明
    round_tile = comp.place(torch_to_pil(logo[0]), 100, 100, comp.FIT_COVER, comp.ALIGN_CENTER, 20)
    ra = round_tile.getchannel("A")
    assert ra.getpixel((0, 0)) == 0 and ra.getpixel((99, 99)) == 0, "圆角四角应当透明"

    # 合并说明里要写清画布折算
    assert "折算" in info, info

    # 没有素材：原样返回，不报错
    same, msg = comp.composite(torch_to_pil(base[0]), layout, [])
    assert same.size == (500, 500) and "没有接入素材" in msg, msg

    # 没有版式：明确报错而不是静默出黑图
    try:
        comp.composite(torch_to_pil(base[0]), "", [torch_to_pil(logo[0])])
    except ValueError as exc:
        assert "版式数据" in str(exc) or "版式" in str(exc), exc
    else:
        raise AssertionError("layout 为空时应当报错")

    # 贴到不存在的框号：跳过并提示
    _, msg2 = comp.composite(torch_to_pil(base[0]), layout, [torch_to_pil(logo[0])], slot_spec="9")
    assert "超出范围" in msg2, msg2

    # 默认只挑 obj 框：把文字框挪到第一个，素材应当落到 obj 框（右下），而不是左上
    text_first = json.dumps(
        {
            "width": 1000,
            "height": 1000,
            "boxes": [
                {"index": 1, "type": "text", "bbox_px": [0, 0, 200, 200], "text": "标题"},
                {"index": 2, "type": "obj", "bbox_px": [900, 900, 1000, 1000], "desc": "logo"},
            ],
        },
        ensure_ascii=False,
    )
    pxt = node.compose(base=base, layout=text_first, image=logo, save=False)["result"][0][0]
    assert float(pxt[480, 480, 0]) > 0.9 and float(pxt[50, 50, 0]) < 0.1, "默认应当跳过文字框"

    # v1.7.1 容错：手填尺寸要说清「这不是版式数据」
    for typed in ("300,300", "300x300", "1024 × 768"):
        try:
            comp.load_layout(typed)
        except ValueError as exc:
            assert "尺寸" in str(exc), exc
        else:
            raise AssertionError(f"「{typed}」应当被认成尺寸并报错")

    # 前后夹着文字也能解析（有人会把说明一起复制进来）
    wrapped = "坐标如下：" + layout
    w2, h2, b2 = comp.load_layout(wrapped)
    assert (w2, h2) == (1000, 1000) and len(b2) == 2, (w2, h2, len(b2))

    # 直接喂原生画布数据（editor_state 数组），画布尺寸按最大边界推断
    raw_boxes = [{"x": 0, "y": 0, "width": 400, "height": 300, "metadata": {"type": "obj", "desc": "左"}}]
    w3, h3, b3 = comp.load_layout(raw_boxes)
    assert (w3, h3) == (400, 300) and b3[0]["bbox"] == (0.0, 0.0, 400.0, 300.0), (w3, h3, b3)

    # 空数组 / 空对象：明确报错而不是静默
    for bad in ("[]", "{}"):
        try:
            comp.load_layout(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"「{bad}」应当报错")

    print("  [ok] 排版合成（坐标折算 / 指定框号 / 内边距 / contain 透明 / 圆角 / 空输入兜底）")


def check_composite_alpha(pkg):
    """v1.8.0 透明通道：蒙版恢复 alpha + 边缘连通去背景（不误伤内部白）。"""
    import json

    import torch
    from PIL import Image, ImageDraw

    from comfy_draftbench.draftbench import composite as comp

    node = pkg.NODE_CLASS_MAPPINGS["DraftbenchComposite"]()

    layout = json.dumps(
        {
            "width": 1000,
            "height": 1000,
            "boxes": [{"index": 1, "type": "obj", "bbox_px": [0, 0, 200, 200], "desc": "logo"}],
        },
        ensure_ascii=False,
    )
    base = torch.zeros(1, 500, 500, 3)  # 底图全黑
    white = torch.ones(1, 8, 8, 3)  # 素材全白（模拟 PNG 丢了 alpha 后的白底）

    # 1) alpha_from_mask：MASK 1=透明 → alpha 255=不透明
    mask = torch.ones(8, 8)
    mask[3:5, 3:5] = 0.0
    alpha = comp.alpha_from_mask(mask)
    assert alpha.size == (8, 8) and alpha.getpixel((4, 4)) == 255, "蒙版 0 处应当不透明"
    assert alpha.getpixel((0, 0)) == 0, "蒙版 1 处应当完全透明"

    # 2) 接蒙版贴图：只有中心留下，四周露出底图
    out = node.compose(base=base, layout=layout, image=white, alpha_mask=mask, save=False)
    px = out["result"][0][0]
    assert float(px[50, 50, 0]) > 0.9, "蒙版内应当贴上素材"
    assert float(px[3, 3, 0]) < 0.1, "蒙版外必须透明，露出底图"

    # 3) 没蒙版、不处理：整块贴上（复现旧行为，说明去背景是可选开关）
    plain = node.compose(base=base, layout=layout, image=white, save=False)["result"][0][0]
    assert float(plain[3, 3, 0]) > 0.9, "不开去背景时应当整块贴上"

    # 3b) v1.9.2 多素材多蒙版：alpha_mask / alpha_mask_2 按序号各管一张
    layout2 = json.dumps(
        {
            "width": 1000,
            "height": 1000,
            "boxes": [
                {"index": 1, "type": "obj", "bbox_px": [0, 0, 200, 200], "desc": "logo"},
                {"index": 2, "type": "obj", "bbox_px": [800, 800, 1000, 1000], "desc": "badge"},
            ],
        },
        ensure_ascii=False,
    )
    keep_all = torch.zeros(200, 200)  # 0 = 不透明（全保留）
    keep_none = torch.ones(200, 200)  # 1 = 全透明
    two = node.compose(
        base=base,
        layout=layout2,
        image=white,
        image_2=white,
        alpha_mask=keep_all,
        alpha_mask_2=keep_none,
        save=False,
    )
    px2 = two["result"][0][0]
    # 框1 = (0,0)-(100,100) 贴第1张（全保留）；框2 = (400,400)-(500,500) 贴第2张（全透明）
    assert float(px2[50, 50, 0]) > 0.9, "第 1 张素材应当按自己的蒙版贴上"
    assert float(px2[450, 450, 0]) < 0.1, "第 2 张素材接了「全透明」蒙版，不该留下"

    # 蒙版序号错位也要对得上：只有 image_2 时，alpha_mask_2 应当跟着它
    only_second = node.compose(
        base=base, layout=layout2, image=None, image_2=white, alpha_mask_2=keep_none, save=False
    )["result"][0][0]
    assert float(only_second[50, 50, 0]) < 0.1, "只接第 2 路时，蒙版要按序号落到它身上（配错就会贴成白块）"

    # 4) 自动去背景：白底抠掉，被红圈包围的大块白保留、小洞也抠掉
    art = Image.new("RGB", (40, 40), (255, 255, 255))
    d = ImageDraw.Draw(art)
    d.ellipse([4, 4, 35, 35], fill=(230, 60, 40))
    d.rectangle([12, 12, 24, 24], fill=(255, 255, 255))  # 13x13 = 169px 内部大块白
    d.rectangle([28, 28, 29, 29], fill=(255, 255, 255))  # 2x2 小洞（在红圈内部、不碰边缘）
    keyed, why = comp.key_background(art, comp.KEY_AUTO, 12)
    ka = keyed.getchannel("A")
    assert ka.getpixel((0, 0)) == 0, f"白边应当被抠透（{why}）"
    assert ka.getpixel((18, 18)) == 255, "被红圈包住的大块白不能抠（设计元素）"
    assert ka.getpixel((28, 28)) == 0, "被包住的小洞要一起抠（字缝类）"
    assert ka.getpixel((16, 28)) == 255, "红色主体必须保留"

    # 抠完后贴到底图：四角漏黑、中间有红
    from comfy_draftbench.draftbench.media import pil_to_tensor

    out2 = node.compose(
        base=base, layout=layout, image=pil_to_tensor(keyed), key_bg=comp.KEY_AUTO, save=False
    )["result"][0][0]
    assert float(out2[2, 2, 0]) < 0.1, "白底抠掉后角落应当是底图"
    assert float(out2[50, 50, 0]) > 0.3, "主体应当贴上"

    # 5) 四角颜色不一致的图（照片）：自动模式放弃处理并说明原因
    photo = Image.new("RGB", (20, 20), (200, 30, 30))
    ImageDraw.Draw(photo).rectangle([0, 0, 9, 9], fill=(20, 200, 60))
    same, note = comp.key_background(photo, comp.KEY_AUTO, 12)
    assert same is photo and "四角" in note, note

    # 6) 纯黑底也能抠
    black_bg = Image.new("RGB", (10, 10), (0, 0, 0))
    ImageDraw.Draw(black_bg).rectangle([3, 3, 6, 6], fill=(255, 255, 0))
    k2, _ = comp.key_background(black_bg, comp.KEY_BLACK, 12)
    assert k2.getchannel("A").getpixel((0, 0)) == 0 and k2.getchannel("A").getpixel((4, 4)) == 255, "黑底抠图"

    # 7) 保存的 PNG 必须带 alpha（透明才不会被存回白底）
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "alpha.png")
        keyed.save(path, format="PNG")
        again = Image.open(path).convert("RGBA")
        assert again.getchannel("A").getpixel((0, 0)) == 0, "存盘后透明通道必须还在"

    print("  [ok] 透明通道（蒙版恢复 alpha / 边缘连通去背景 / 不误伤内部白 / PNG 保 alpha）")


def check_design_layers(pkg):
    """v1.10.0 分层导出：合成节点给出分层数据 → 设计稿导出写出真图层 PSD / AI。"""
    import json
    import tempfile

    import torch

    from comfy_draftbench.draftbench.design_export import write_ai_layered, write_psd_layered
    from comfy_draftbench.nodes import composite_node as cn
    from comfy_draftbench.nodes import design_node as dn
    from comfy_draftbench.draftbench.media import pil_to_tensor, tensor_to_pil

    layout = json.dumps(
        {
            "width": 200,
            "height": 300,
            "boxes": [{"index": 1, "type": "obj", "bbox_px": [10, 20, 60, 70], "desc": "logo"}],
        },
        ensure_ascii=False,
    )

    with tempfile.TemporaryDirectory() as tmp:
        def _out(sub=""):
            path = os.path.join(tmp, sub) if sub else tmp
            os.makedirs(path, exist_ok=True)
            return path

        original_out = cn.output_dir
        cn.output_dir = _out
        try:
            base = torch.zeros(1, 300, 200, 3)
            logo = torch.ones(1, 40, 40, 3)  # 纯白素材，贴进框后应占 50x50
            node = pkg.NODE_CLASS_MAPPINGS["DraftbenchComposite"]()
            out = node.compose(base=base, layout=layout, image=logo, save=True)
            _, _, layers_json = out["result"]
            assert layers_json, "合成节点没给出分层数据"

            data = json.loads(layers_json)
            assert data["width"] == 200 and data["height"] == 300, data
            assert os.path.isfile(data["base"]), data["base"]
            assert len(data["items"]) == 1, data["items"]
            item = data["items"][0]
            assert (item["x"], item["y"], item["w"], item["h"]) == (10, 20, 50, 50), item
            assert os.path.isfile(item["png"]), item["png"]

            # 导出节点读这份分层数据 → 两层（底图 + 素材）
            stack = dn._load_layer_stack(layers_json)
            assert stack and len(stack) == 2, stack
            assert [s["name"] for s in stack] == ["底图", "素材 1"], stack
            assert dn._load_layer_stack("") is None
            assert dn._load_layer_stack('{"base": "no/such.png"}') is None, "坏路径应当降级而不是抛错"

            canvas = tensor_to_pil(out["result"][0][0])
            psd_path = os.path.join(tmp, "layered.psd")
            write_psd_layered(psd_path, canvas, stack)
            ai_path = os.path.join(tmp, "layered.ai")
            write_ai_layered(ai_path, canvas, stack)
            assert os.path.getsize(psd_path) > 1000, "分层 PSD 太小，可能只写了头"

            try:
                from psd_tools import PSDImage
            except ImportError:
                PSDImage = None
            if PSDImage is not None:
                psd = PSDImage.open(psd_path)
                names = [layer.name for layer in psd]
                assert names == ["底图", "素材 1"], f"图层顺序/中文名不对：{names}"
                assert psd[1].bbox == (10, 20, 60, 70), psd[1].bbox
                merged = psd.composite(force=True)
                assert merged.getpixel((30, 40))[0] > 240, "素材层应当盖在底图上面（顺序反了）"
                assert merged.getpixel((150, 200))[0] < 20, "框外应当还是底图"
                del psd

            # AI：PDF 兼容 + 两个 OCG 图层
            with open(ai_path, "rb") as fh:
                ai = fh.read()
            assert ai[:8] == b"%PDF-1.4" and ai.rstrip().endswith(b"%%EOF"), "AI 结构不完整"
            assert b"/OCProperties" in ai and ai.count(b"/Type /OCG") == 2, "AI 应当有 2 个图层（OCG）"
            assert b"/SMask" in ai, "AI 素材层要带透明"
            start = int(ai.rsplit(b"startxref", 1)[1].split()[0])
            assert ai[start:start + 4] == b"xref", "PDF xref 偏移不对"

            # 导出节点走一遍真流程：接分层数据 → 多图层；不接 → 单图层
            original_save = dn.save_rgba_preview
            original_out2 = dn.output_dir
            dn.save_rgba_preview = lambda image, subdir="draftbench_export": {"filename": "x.png"}
            dn.output_dir = _out
            try:
                exporter = pkg.NODE_CLASS_MAPPINGS["DraftbenchExport"]()
                res = exporter.export(
                    image=out["result"][0], filename_prefix="draftbench/design", layers=layers_json
                )
                paths = res["result"][0].split("\n")
                assert len(paths) == 2, paths
                psd_file = [p for p in paths if p.endswith(".psd")][0]
                ai_file = [p for p in paths if p.endswith(".ai")][0]
                assert os.path.getsize(psd_file) > os.path.getsize(ai_file), "PSD 应当比 AI 大"

                flat = exporter.export(
                    image=out["result"][0], filename_prefix="draftbench/design", layers=""
                )
                flat_psd = [p for p in flat["result"][0].split("\n") if p.endswith(".psd")][0]
                if PSDImage is not None:
                    one = PSDImage.open(flat_psd)
                    assert len(list(one)) == 1, "没接分层数据时应该还是单图层"
                    del one
            finally:
                dn.save_rgba_preview = original_save
                dn.output_dir = original_out2
        finally:
            cn.output_dir = original_out

    print("  [ok] 分层导出（底图/素材分图层 · 图层顺序 · 中文图层名 · AI 的 OCG 图层 · 无分层数据时降级）")


def check_text_layers(pkg):
    """v1.11.0 文案图层：一条文案 → 一个文字框 → 一层，字体缺失要报错，底图不能被烤进文字。"""
    import json
    import tempfile

    import numpy as np
    import torch

    from comfy_draftbench.draftbench import text_layer as tl
    from comfy_draftbench.draftbench.design_export import write_psd_layered
    from comfy_draftbench.nodes import composite_node as cn
    from comfy_draftbench.nodes import design_node as dn

    # 1) 拆分：一行一条、空行忽略、首尾空白去掉
    assert tl.split_copies("标题\n\n  副标题  \n") == ["标题", "副标题"], tl.split_copies("标题\n\n  副标题  \n")
    assert tl.split_copies("") == [] and tl.split_copies(None) == []

    # 2) 颜色
    assert tl.parse_color("#FFFFFF") == (255, 255, 255), tl.parse_color("#FFFFFF")
    assert tl.parse_color("1a2B3c") == (26, 43, 60), tl.parse_color("1a2B3c")
    assert tl.parse_color("#fff") == (255, 255, 255)
    assert tl.parse_color("乱填") == (255, 255, 255), "解析不了要用兜底色，不能抛错"

    # 3) 字体：本机没有字体时这套检查跳过（容器里可能真没有中文字体）
    if not tl._index():
        print("  [skip] 本机没有可用字体，跳过文案渲染检查")
        return
    path = tl.resolve_font("")
    assert os.path.isfile(path), path
    try:
        tl.resolve_font("不存在的字体名")
    except ValueError as exc:
        assert "没找到" in str(exc) and "可用字体" in str(exc), exc
    else:
        raise AssertionError("字体找不到时必须报错，不能静默出方块")
    try:
        tl.resolve_font("", "C:\\no\\such\\font.ttf")
    except ValueError as exc:
        assert "找不到" in str(exc), exc
    else:
        raise AssertionError("乱填的字体文件路径必须报错")

    # 4) 渲染：字落在框里，且不是整块填满（说明真在画字，不是糊一块底色）
    tile, meta = tl.render_text("Test 测试", 200, 60, path, 0, 1.2, (255, 255, 255), "居中", True)
    assert tile.size == (200, 60) and tile.mode == "RGBA", (tile.size, tile.mode)
    arr = np.asarray(tile)[..., 3]
    assert arr.max() == 255, "字没画出来"
    assert arr.min() == 0, "字外应当透明"
    assert meta["size"] > 0 and meta["lines"] >= 1, meta

    # 自动缩字号：同样长的字塞进更小的框，字号必须变小
    _, small = tl.render_text("很长很长的一行文案需要自动缩小字号才能放得下", 120, 40, path, 0, 1.2)
    _, big = tl.render_text("很长很长的一行文案需要自动缩小字号才能放得下", 600, 200, path, 0, 1.2)
    assert small["size"] < big["size"], (small, big)

    # v1.12.0 按面积自适应：同一个框里字数越少字越大；框放大一倍字号也跟着放大
    _, short = tl.render_text("春日", 400, 200, path, 0, 1.2)
    _, long_one = tl.render_text("春日限定山野露营计划把帐篷扎进云里", 400, 200, path, 0, 1.2)
    assert short["size"] > long_one["size"], (short, long_one)
    _, half_box = tl.render_text("春日", 200, 100, path, 0, 1.2)
    assert abs(short["size"] - half_box["size"] * 2) <= 3, (short, half_box)

    # 字号比例：50% 差不多是顶满的一半
    _, ratio50 = tl.render_text("春日", 400, 200, path, 0, 1.2, size_ratio=50)
    assert abs(ratio50["size"] - short["size"] * 0.5) <= 3, (ratio50, short)

    # 固定字号 + 关掉自动缩：严格用填的字号
    _, fixed = tl.render_text("很长很长的一行文案", 120, 40, path, 40, 1.2, auto_shrink=False)
    assert fixed["size"] == 40, fixed

    layout = json.dumps(
        {
            "width": 200,
            "height": 300,
            "boxes": [
                {"index": 1, "type": "obj", "bbox_px": [10, 20, 60, 70], "desc": "logo"},
                {"index": 2, "type": "text", "bbox_px": [10, 150, 190, 200], "text": "标题"},
                {"index": 3, "type": "text", "bbox_px": [10, 210, 190, 250], "text": "副标题"},
            ],
        },
        ensure_ascii=False,
    )

    with tempfile.TemporaryDirectory() as tmp:
        def _out(sub=""):
            d = os.path.join(tmp, sub) if sub else tmp
            os.makedirs(d, exist_ok=True)
            return d

        original_out = cn.output_dir
        cn.output_dir = _out
        try:
            base = torch.zeros(1, 300, 200, 3)
            logo = torch.ones(1, 40, 40, 3)
            node = pkg.NODE_CLASS_MAPPINGS["DraftbenchComposite"]()

            # 5) 两条文案 → 两个文字框；素材照旧贴 obj 框
            out = node.compose(
                base=base, layout=layout, image=logo, text="春季上新\n限时五折", save=True
            )
            image, info, layers_json = out["result"]
            canvas_pil = torch_to_pil(image)
            px = image[0]
            assert float(px[150:200, 10:190].max()) > 0.9, "第一条文案没画进框2"
            assert float(px[210:250, 10:190].max()) > 0.9, "第二条文案没画进框3"
            assert "文案 2 条" in info, info
            assert layers_json, "文案应当也进分层数据"

            data = json.loads(layers_json)
            names = [it["name"] for it in data["items"]]
            assert names[0] == "素材 1", names
            assert names[1].startswith("文案 1 · ") and names[2].startswith("文案 2 · "), names
            text_item = data["items"][1]
            assert (text_item["x"], text_item["y"], text_item["w"], text_item["h"]) == (10, 150, 180, 50), text_item
            assert text_item["box"] == 2, text_item

            # 6) 底图那层必须是「没贴过任何东西」的原图：关掉文案层，字就该消失
            from PIL import Image as PILImage

            base_png = PILImage.open(data["base"]).convert("RGBA")
            bottom = np.asarray(base_png)
            assert bottom[150:200, 10:190, :3].max() < 3, "底图里不该烤进文案（否则关图层字还在）"
            assert bottom[20:70, 10:60, :3].max() < 3, "底图里也不该烤进素材"
            logo_png = np.asarray(PILImage.open(data["items"][0]["png"]).convert("RGBA"))
            assert logo_png[..., :3].max() > 240, "素材层自己要带着 logo"

            stack = dn._load_layer_stack(layers_json)
            assert [s["name"] for s in stack][:2] == ["底图", "素材 1"], stack
            assert stack[2]["name"].startswith("文案 1 · "), stack
            psd_path = os.path.join(tmp, "text.psd")
            write_psd_layered(psd_path, canvas_pil, stack)
            try:
                from psd_tools import PSDImage
            except ImportError:
                PSDImage = None
            if PSDImage is not None:
                psd = PSDImage.open(psd_path)
                got = [layer.name for layer in psd]
                assert got[:2] == ["底图", "素材 1"] and got[2].startswith("文案 1 · "), got
                merged = psd.composite(force=True)
                assert np.asarray(merged.crop((10, 150, 190, 200)))[..., 0].max() > 60, "文案层应当盖在底图上"
                assert merged.getpixel((100, 130))[0] < 20, "文案框外应当还是黑底"
                del psd

            # 7) 文案比文字框多：多的不排，日志点名
            many = node.compose(
                base=base, layout=layout, image=logo, text="一\n二\n三", save=False
            )
            assert "多出的 1 条" in many["result"][1], many["result"][1]

            # 8) 有文案但一个文字框都没画：明确提示，不静默
            only_obj = json.dumps(
                {"width": 200, "height": 300, "boxes": [{"index": 1, "type": "obj", "bbox_px": [10, 20, 60, 70]}]},
                ensure_ascii=False,
            )
            none = node.compose(base=base, layout=only_obj, text="孤零零一条", save=False)
            assert "没有文字框" in none["result"][1], none["result"][1]

            # 9) 文案框留空：一个字不画（老工作流不受影响）
            empty = node.compose(base=base, layout=layout, image=logo, text="", save=False)
            assert "文案" not in empty["result"][1], empty["result"][1]
        finally:
            cn.output_dir = original_out

    print("  [ok] 文案图层（一行一条 / 字体缺失报错 / 面积自适应与比例 / 固定字号不缩 / 进文字框 / 图层名与矩形 / 底图不被烤字 / 多出的文案有提示）")


def check_grid_node(pkg):
    """v2.4.0 宫格拼图：自动/指定列数、最长边口径、透明保留与蒙版。"""
    import numpy as np
    import torch
    from PIL import Image

    from comfy_draftbench.draftbench.grid import compose_grid, describe, plan_grid

    assert plan_grid(1) == (1, 1), plan_grid(1)
    assert plan_grid(2) == (2, 1), plan_grid(2)
    assert plan_grid(3) == (2, 2), plan_grid(3)
    assert plan_grid(4) == (2, 2), plan_grid(4)
    assert plan_grid(5) == (3, 2), plan_grid(5)
    assert plan_grid(6, 2) == (2, 3), plan_grid(6, 2)

    colors = [(220, 40, 40), (40, 180, 60), (40, 80, 220), (230, 200, 60)]
    imgs = [Image.new("RGB", (300, 400), c) for c in colors]

    canvas, info = compose_grid(imgs, long_side=2048, columns=0, gap=0)
    assert max(canvas.size) == 2048, canvas.size
    assert canvas.mode == "RGBA", canvas.mode
    assert info["cols"] == 2 and info["rows"] == 2, info
    assert describe(info).startswith("宫格 2×2"), describe(info)
    assert "透明底" in describe(info), describe(info)

    # 固定 2 列 + 间距：间距处必须是透明的，最长边仍是目标值
    canvas2, info2 = compose_grid(imgs, long_side=1200, columns=2, gap=24)
    assert max(canvas2.size) == 1200, canvas2.size
    gap_px = canvas2.getpixel((info2["width"] // 2, 60))
    assert gap_px[3] == 0, gap_px

    # 透明图：原样保留 alpha，四角仍透明
    logo = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    logo.paste((0, 120, 220, 255), (40, 40, 160, 160))
    canvas3, info3 = compose_grid([logo, logo], long_side=800)
    assert canvas3.mode == "RGBA", canvas3.mode
    assert canvas3.getpixel((3, 3))[3] == 0, canvas3.getpixel((3, 3))
    assert canvas3.getpixel((info3["width"] // 2, info3["height"] // 2))[3] == 0

    # 节点：批量图 + 蒙版 + 不落盘；不再有底色 / 抠图相关的控件
    node = pkg.NODE_CLASS_MAPPINGS["DraftbenchGrid"]()
    schema = pkg.NODE_CLASS_MAPPINGS["DraftbenchGrid"].INPUT_TYPES()
    assert "long_side" in schema["required"], schema["required"]
    assert "image" in schema.get("optional", {}) and "mask" in schema.get("optional", {})
    for gone in ("fill_bg", "bg_color", "key_bg", "key_tolerance", "edge_shrink", "seg_prompt", "sam3_model"):
        assert gone not in schema.get("optional", {}), f"宫格不该再有 {gone}"

    def tensor(rgb, size=(120, 160)):
        arr = np.zeros((1, size[1], size[0], 3), dtype=np.float32)
        arr[..., 0], arr[..., 1], arr[..., 2] = [c / 255.0 for c in rgb]
        return torch.from_numpy(arr)

    batch = torch.cat([tensor(colors[0]), tensor(colors[1])], dim=0)  # 一个 batch 两张
    mask = torch.zeros((1, 160, 120), dtype=torch.float32)
    mask[..., :80] = 1.0  # 左半边透明

    out = node.build(long_side=512, image=batch, image_2=tensor(colors[2]), mask=mask, save=False)
    grid, text = out["result"]
    assert grid.shape[0] == 1 and grid.shape[-1] == 4, grid.shape
    assert max(grid.shape[1], grid.shape[2]) == 512, grid.shape
    assert "宫格" in text and "3 张" in text, text

    print("  [ok] 宫格拼图（自动列数 / 指定列数 / 最长边 / 间距透明 / 透明保留 / 蒙版 / 批量图）")


def check_text_markers(pkg):
    """v1.12.0 行内标记：行首 [字号=48 色=#C43E30 字体=黑体 对齐=右] 只改这一条。"""
    import json

    import numpy as np
    from PIL import Image

    from comfy_draftbench.draftbench import composite as comp
    from comfy_draftbench.draftbench import text_layer as tl

    # 1) 键值写法
    body, opts = tl.parse_line("[字号=48 色=#C43E30 字体=黑体 对齐=右] 春日限定")
    assert body == "春日限定", body
    assert opts == {"size": 48, "color": "#C43E30", "font": "黑体", "align": "右"}, opts

    # 2) 简写写法：纯数字=字号、#开头=颜色、对齐词、本机字体名
    body, opts = tl.parse_line("[48 #C43E30 右] 春日限定")
    assert body == "春日限定", body
    assert opts["size"] == 48 and opts["color"] == "#C43E30" and opts["align"] == "右", opts

    # 2.5) 字号带 px 单位（v1.14.0：面板里写的是 px，手写 48px / 48 都要认）
    for raw in ("[字号=48px] 文案", "[字号=48PX] 文案", "[48px] 文案", "[48] 文案"):
        body, opts = tl.parse_line(raw)
        assert body == "文案" and opts.get("size") == 48, (raw, body, opts)

    _, opts = tl.parse_line("[行距=1.6] 文案")
    assert abs(opts["gap"] - 1.6) < 1e-6, opts

    if tl._index():
        font_name = tl.font_names()[0]
        _, opts = tl.parse_line(f"[{font_name}] 文案")
        assert opts.get("font") == font_name, opts

    # 带空格的字体名用引号包起来（比如「微软雅黑 粗体」）
    _, opts = tl.parse_line('[字体="微软雅黑 粗体" 字号=48] 文案')
    assert opts.get("font") == "微软雅黑 粗体" and opts.get("size") == 48, opts

    # 3) 认不出来就原样当正文（正文里的方括号不能被吃掉）
    for raw in ("[新品] 春日限定", "春日限定 [48]", "[字号=abc] 文案", "[字号=48 文案"):
        body, opts = tl.parse_line(raw)
        assert opts == {} and body == raw, (raw, body, opts)

    if not tl._index():
        print("  [skip] 本机没有可用字体，跳过标记渲染检查")
        return

    # 4) 真渲染：第二条用红色小字，颜色和字号都得跟第一条不一样
    layout = json.dumps(
        {
            "width": 200,
            "height": 100,
            "boxes": [
                {"index": 1, "type": "text", "bbox_px": [0, 0, 200, 50]},
                {"index": 2, "type": "text", "bbox_px": [0, 50, 200, 100]},
            ],
        },
        ensure_ascii=False,
    )
    base = Image.new("RGBA", (200, 100), (0, 0, 0, 255))
    layers: list[dict] = []
    canvas, info = comp.composite(
        base,
        layout,
        [],
        copy_text="默认白字\n[色=#FF0000 字号=20] 红色小字",
        font_path=tl.resolve_font(""),
        layers=layers,
    )
    assert "文案 2 条" in info, info
    assert [l["name"].split(" ")[0] for l in layers] == ["文案", "文案"], [l["name"] for l in layers]
    first = np.asarray(layers[0]["image"])
    second = np.asarray(layers[1]["image"])
    assert first[..., 0].max() > 200 and first[..., 1].max() > 200, "第一条应当还是白色"
    assert second[..., 0].max() > 200 and second[..., 1].max() < 60, "第二条应当是红色"
    assert layers[0]["y"] == 0 and layers[1]["y"] == 50, [l["y"] for l in layers]

    # 5) 只有标记没有正文：跳过并提示，不当成空框炸掉
    _, info2 = comp.composite(
        base, layout, [], copy_text="[字号=30]", font_path=tl.resolve_font("")
    )
    assert "只有标记" in info2, info2

    print("  [ok] 行内标记（键值 / 简写 / 认不出当正文 / 逐条改色与字号 / 空标记提示）")


def check_usage():
    """v2.9.0：文本 / 图像 / 视频三种 usage 形态都要能整理成一行中文日志。"""
    from comfy_draftbench.draftbench.usage import format_usage, usage_line

    cases = [
        # 文本（OpenAI 兼容，带 details 里的 0 分项）
        (
            {
                "prompt_tokens": 7860,
                "completion_tokens": 1662,
                "total_tokens": 9522,
                "prompt_tokens_details": {"cached_tokens": 0, "audio_tokens": 0},
                "completion_tokens_details": {"reasoning_tokens": 0},
            },
            "输入 7,860 · 输出 1,662 · 合计 9,522 tokens",
        ),
        # 图像（gpt-image 系）
        (
            {"input_tokens": 123, "output_tokens": 456, "total_tokens": 579},
            "输入 123 · 输出 456 · 合计 579 tokens",
        ),
        # 视频（方舟 Seedance，嵌在 output 里）
        ({"output": {"video_tokens": 260100}}, "视频 260,100 tokens"),
        # 图像按张计费（方舟 Seedream，只给 1.5K/2K/4K 的张数）
        ({"output": {"image_1_5k_count": 1}}, "1.5K 图 1 张"),
        ({"output": {"image_2k_count": 2}}, "2K 图 2 张"),
        # 只有合计
        ({"total_tokens": 5}, "合计 5 tokens"),
        # 没给合计：输入 + 输出补一个
        ({"input_tokens": 7, "output_tokens": 3}, "输入 7 · 输出 3 · 合计 10 tokens"),
        # 认不出来就不打印
        ({}, ""),
        (None, ""),
        ({"foo": "bar"}, ""),
    ]
    for usage, expect in cases:
        got = format_usage(usage)
        assert got == expect, f"usage={usage} 期望 {expect!r}，实际 {got!r}"

    assert usage_line({"output": {"video_tokens": 100}}, "视频") == "用量（视频）：视频 100 tokens"
    assert usage_line({}, "图像") == ""
    print("  [ok] 用量格式（文本 / 图像 / 视频 / 合计兜底 / 无字段时不打印）")


def check_image_async():
    """v2.9.1：seedream 这类异步任务回执要能被认出并拼对轮询路径。"""
    from comfy_draftbench.draftbench.http_api import APIError
    from comfy_draftbench.nodes.image_node import _is_param_error, _poll_path

    # 方舟 seedream 拒收 quality 时的原话，必须判成「参数问题」才会触发精简重试
    exc = APIError(
        "POST .../images/generations 返回 HTTP 400：Invalid image parameters for the selected model",
        status=400,
        body='{"error":{"code":"invalid_parameter","message":"Invalid image parameters for the selected model"}}',
    )
    assert _is_param_error(exc) is True, "seedream 的 400 应触发精简参数重试"
    # multipart 编码问题不是参数问题，不能被当成参数错去砍字段
    assert _is_param_error(APIError("Request body must be valid UTF-8", 400, "Request body must be valid UTF-8")) is False

    assert _poll_path({"poll_url": "/unified/v1/tasks/abc"}, "abc") == "/tasks/abc"
    assert _poll_path({"poll_url": "https://gw.example.com/unified/v1/tasks/abc"}, "abc") == "/tasks/abc"
    assert _poll_path({}, "abc") == "/tasks/abc"
    print("  [ok] 图像异步任务（seedream 400 识别 + poll_url 折算）")


def check_proxy_fallback():
    """v2.8.4：环境变量带来的代理死掉时要自动退直连，别让整条链路跟着废。"""
    import requests

    from comfy_draftbench.draftbench import http_api
    from comfy_draftbench.draftbench.config import APIConfig

    class FakeSession:
        def __init__(self):
            self.trust_env = True
            self.proxies = {}
            self.seen = []

        def request(self, method, url, **kwargs):
            self.seen.append(self.trust_env)
            if self.trust_env:
                raise requests.exceptions.ProxyError(
                    "Unable to connect to proxy', NewConnectionError("
                    "'<urllib3.connection.HTTPSConnection object>': Failed to establish a new connection: "
                    "[WinError 10061] 由于目标计算机积极拒绝，无法连接。"
                )

            class Resp:
                status_code = 200
                content = b'{"ok": true}'
                text = '{"ok": true}'

                def json(self):
                    return {"ok": True}

            return Resp()

    os.environ["HTTPS_PROXY"] = "http://127.0.0.1:7892"
    try:
        cfg = APIConfig(base_url="http://example.invalid/v1", api_key="sk-test")
        session = FakeSession()
        data = http_api.request_json(session, cfg, "GET", "http://example.invalid/v1/chat/completions")
        assert data == {"ok": True}, data
        assert session.seen == [True, False], session.seen
        assert session.trust_env is False, "兜底后应保持直连，别每次都撞一遍挂掉的代理"

        # 节点里手填了代理就听用户的，不许偷偷切直连
        cfg2 = APIConfig(
            base_url="http://example.invalid/v1", api_key="sk-test",
            proxy="http://127.0.0.1:7893", max_retries=0,
        )
        session2 = FakeSession()
        try:
            http_api.request_json(session2, cfg2, "GET", "http://example.invalid/v1/x")
        except http_api.APIError:
            pass
        else:
            raise AssertionError("手填代理连不上时应直接报错")
        assert session2.trust_env is True, "手填代理时不该改直连"
        print("  [ok] 代理挂掉 → 自动直连重试；手填代理 → 不干预")
    finally:
        os.environ.pop("HTTPS_PROXY", None)


def torch_to_pil(tensor):
    from comfy_draftbench.draftbench.media import tensor_to_pil

    return tensor_to_pil(tensor)


def check_naming(pkg):
    """v2.15.0 命名统一：输出名全中文（只允许数字），输入控件的显示名也全中文。"""
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "draftbench.js")
    with open(web, encoding="utf-8") as handle:
        js = handle.read()

    latin = [ch for ch in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"]

    def block(node_name):
        # 取出 LABELS 里某个节点的映射块（缩进两级，遇 "}," 结束）
        start = js.find(f"  {node_name}: {{")
        assert start >= 0, f"LABELS 里没有 {node_name} 这一块"
        end = js.find("\n  },", start)
        assert end > start, f"LABELS 里 {node_name} 这一块没闭合"
        return js[start:end]

    for name, cls in pkg.NODE_CLASS_MAPPINGS.items():
        for out in getattr(cls, "RETURN_NAMES", ()):
            bad = [ch for ch in out if ch in latin]
            assert not bad, f"{name} 的输出名「{out}」还夹着英文"
        schema = cls.INPUT_TYPES()
        keys = []
        for grp in ("required", "optional"):
            for key, spec in schema.get(grp, {}).items():
                opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                # 隐藏控件没有面板标签，不需要中文名
                if opts.get("hidden") or key.startswith("_"):
                    continue
                keys.append(key)
        text = block(name)
        missing = [k for k in keys if f'{k}:' not in text]
        assert not missing, f"{name} 这些控件没有中文名，面板上会露英文：{missing}"
        for key in keys:
            line = text[text.index(f"  {key}:") if f"  {key}:" in text else text.index(f"{key}:") :].splitlines()[0]
            value = line.split(":", 1)[1].strip().rstrip(",").strip().strip('"')
            # 文件格式名（PSD / AI）和括号里的单位（px / 秒 / K / %）不算中英混排
            head = value.split("(")[0]
            if head in ("保存 PSD", "保存 AI"):
                continue
            assert not [ch for ch in head if ch in latin], f"{name}.{key} 的中文名「{value}」夹着英文"
    print(f"  [ok] 命名统一：{len(pkg.NODE_CLASS_MAPPINGS)} 个节点的输入输出全中文")


def check_model_presets(pkg):
    """v2.16.0 配置节点的模型预设：生成节点优先，留空才吃配置，都没有用内置默认。"""
    from comfy_draftbench.draftbench.config import (
        CUSTOM_MODEL,
        DEFAULT_IMAGE_MODEL,
        NO_MODEL,
        pick_model,
        resolve_model_choice,
    )

    logs = []
    cfg = pkg.NODE_CLASS_MAPPINGS["DraftbenchConfig"]()
    built = cfg.build(
        base_url="https://gw.example.com/v1",
        api_key="sk-test-1234567890",
        image_model="gpt-image-2.6-flare",
        video_model=CUSTOM_MODEL,
        video_model_custom="doubao-seedance-2-5-flash-261115-r2v",
    )[0]
    assert built.models.get("image") == "gpt-image-2.6-flare", built.models
    assert built.models.get("video") == "doubao-seedance-2-5-flash-261115-r2v", built.models
    assert "text" not in built.models, built.models

    # 生成节点留空 → 取配置节点
    assert pick_model(built, "image", "", DEFAULT_IMAGE_MODEL, logs.append) == "gpt-image-2.6-flare"
    assert logs and "配置节点" in logs[-1], logs
    # 生成节点填了 → 以生成节点为准
    assert pick_model(built, "image", "seedream-3.0", DEFAULT_IMAGE_MODEL, logs.append) == "seedream-3.0"
    assert "已忽略" in logs[-1], logs
    # 两边都没填 → 内置默认
    assert pick_model(built, "text", "", "gpt-4o-mini", logs.append) == "gpt-4o-mini"
    # 不指定 / 自定义
    assert resolve_model_choice(NO_MODEL, "x") == ""
    assert resolve_model_choice(CUSTOM_MODEL, " qwen-image ") == "qwen-image"
    print("  [ok] 模型预设：生成节点 > 配置节点 > 内置默认，冲突时以生成节点为准")


def check_model_catalog():
    """v2.17.0 模型清单可自己维护 + 跑成功的模型自动进下拉。"""
    import json
    import shutil
    import tempfile

    from comfy_draftbench.draftbench import config as cfgmod

    tmp = tempfile.mkdtemp(prefix="dbmodels")
    path = os.path.join(tmp, "models.json")
    os.environ[cfgmod.ENV_MODELS_FILE] = path
    try:
        opts = cfgmod.model_options("image")
        assert os.path.isfile(path), "第一次用到时应把默认清单落盘，方便直接改"
        assert opts[0] == cfgmod.NO_MODEL and opts[-1] == cfgmod.CUSTOM_MODEL, opts
        assert "gpt-image-2.6-flare" in opts, opts

        # 换成自己的清单：这一类就只认清单里的（内置默认不再出现）
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"image": ["my-model-a", " my-model-a ", ""]}, handle, ensure_ascii=False)
        cfgmod._MODELS_CACHE.update({"path": "", "mtime": None, "data": {}})
        opts = cfgmod.model_options("image")
        assert "my-model-a" in opts, opts
        assert opts.count("my-model-a") == 1, f"重名要合并：{opts}"
        assert "gpt-image-2.6-flare" not in opts, opts

        # 别的类别没写这两类，仍用内置默认
        assert "gpt-6-sol" in cfgmod.model_options("text"), "没配的类别要保留内置清单"

        # 跑成功的模型自动记住，排在清单前面
        assert cfgmod.remember_model("image", "my-model-b") is True
        assert cfgmod.remember_model("image", "my-model-b") is False, "同一个模型不用记两次"
        opts = cfgmod.model_options("image")
        assert opts[1] == "my-model-b", opts
        assert "my-model-a" in opts, opts
    finally:
        os.environ.pop(cfgmod.ENV_MODELS_FILE, None)
        shutil.rmtree(tmp, ignore_errors=True)
    print("  [ok] 模型清单：可自己改 json、跑成功的自动进下拉")


def main():
    if len(sys.argv) > 1:
        sys.path.insert(0, sys.argv[1])
    os.environ.setdefault("COMFY_API_KEY", "")

    print("[1/4] 导入节点包")
    pkg = load_package()
    print(f"  [ok] 版本 {pkg.__version__}，注册节点 {list(pkg.NODE_CLASS_MAPPINGS)}")

    print("[2/4] 节点 schema")
    check_schema(pkg)
    check_naming(pkg)
    check_model_presets(pkg)
    check_model_catalog()
    check_multi_image(pkg)
    check_prompt_node(pkg)
    check_mentions(pkg)
    check_preview_node(pkg)
    check_design_export(pkg)
    check_download_route(pkg)
    check_long_image(pkg)
    check_layout_node(pkg)
    check_layout_mentions(pkg)
    check_composite_node(pkg)
    check_composite_alpha(pkg)
    check_design_layers(pkg)
    check_text_layers(pkg)
    check_text_markers(pkg)
    check_grid_node(pkg)

    print("[3/4] 配置与解析")
    check_config()
    check_key_sources()
    check_key_entries()
    check_parsing()
    check_sizing()
    check_usage()
    check_image_async()
    check_proxy_fallback()

    print("[4/4] 媒体编解码")
    check_media()

    print("\n全部自检通过。")


if __name__ == "__main__":
    main()