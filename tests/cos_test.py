"""上传节点自检：离线验配置优先级，联网真传一次图 + 一次视频文件。

用法（在 ComfyUI 的 python 环境里跑，需要能连外网）：
    python tests/cos_test.py "I:/ComfyUI/ComfyUI"
"""

from __future__ import annotations

import importlib.util
import os
import sys
import urllib.request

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


def check_config_precedence():
    from comfy_draftbench.draftbench.cos import load_config, resolve_config

    stored = load_config()
    assert stored.get("bucket"), f"配置文件缺桶名：检查 ~/.draftbench/cos.json"
    # 节点上填的优先于配置文件
    cfg = resolve_config(bucket="override-bucket", region="ap-shanghai")
    assert cfg["bucket"] == "override-bucket", cfg
    assert cfg["region"] == "ap-shanghai", cfg
    assert cfg["secret_id"] == stored["secret_id"], cfg
    # 全空时报错要能看懂
    saved = {k: os.environ.pop(k, None) for k in ("COS_SECRET_ID", "COS_SECRET_KEY", "COS_BUCKET", "COS_REGION")}
    original = load_config
    try:
        import comfy_draftbench.draftbench.cos as cos_mod

        cos_mod.load_config = lambda: {}
        try:
            resolve_config()
        except cos_mod.CosError as exc:
            assert "缺" in str(exc), exc
        else:
            raise AssertionError("空配置没有被拦下")
    finally:
        cos_mod.load_config = original
        for key, value in saved.items():
            if value is not None:
                os.environ[key] = value
    print("  [ok] 配置优先级：节点 > ~/.draftbench/cos.json > 环境变量")


def check_content_type():
    from comfy_draftbench.draftbench.cos import content_type_for

    assert content_type_for("a/b.MP4") == "video/mp4"
    assert content_type_for("x.wav") == "audio/wav"
    assert content_type_for("x.png") == "image/png"
    assert content_type_for("x.unknown") == "application/octet-stream"
    print("  [ok] Content-Type 按扩展名推断")


def check_uri_path():
    from comfy_draftbench.draftbench.cos import object_url

    url = object_url("b-1", "ap-beijing", "draftbench/中文 图.png")
    assert url.startswith("https://b-1.cos.ap-beijing.myqcloud.com/draftbench/"), url
    assert " " not in url, url
    print("  [ok] 中文/空格文件名会被编码")


def _alive(url: str) -> int:
    request = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(request, timeout=60) as response:
        response.read(1)
        return response.status


def check_live_upload(pkg):
    import numpy as np

    node = pkg.NODE_CLASS_MAPPINGS["DraftbenchUpload"]()
    tensor = np.zeros((1, 48, 64, 3), dtype="float32")
    tensor[..., 0] = 0.9

    urls, report = node.upload(folder="draftbench/_test", file_name="selfcheck.png", image=tensor)
    print(report)
    assert urls.startswith("https://"), urls
    assert urls.endswith(".png"), urls
    assert _alive(urls) == 200, urls

    # 走「视频路径」分支：内容随便，只验证签名、PUT 和 URL 拼装
    tmp = os.path.join(PKG_DIR, "tests", "_tmp_clip.mp4")
    with open(tmp, "wb") as handle:
        handle.write(b"\x00" * 1024)
    try:
        urls2, report2 = node.upload(folder="draftbench/_test", video_path=tmp)
        print(report2)
        assert urls2.endswith("_tmp_clip.mp4"), urls2
        assert _alive(urls2) == 200, urls2
    finally:
        os.remove(tmp)
    print("  [ok] 真传：PNG + 本地视频文件，公网均可访问（200）")


def check_empty_raises(pkg):
    node = pkg.NODE_CLASS_MAPPINGS["DraftbenchUpload"]()
    try:
        node.upload(folder="draftbench/_test")
    except ValueError as exc:
        assert "没有可上传的素材" in str(exc), exc
    else:
        raise AssertionError("空输入没有被拦下")
    print("  [ok] 没素材时报错可读")


def check_auto_upload_policy():
    from comfy_draftbench.nodes.video_node import (
        AUTO_UPLOAD_ALWAYS,
        AUTO_UPLOAD_AUTO,
        AUTO_UPLOAD_NEVER,
        _should_auto_upload,
    )

    ark = "doubao-seedance-2-5-flash-261115-r2v"
    assert _should_auto_upload(AUTO_UPLOAD_AUTO, ark) is True, "方舟系在「自动」下应上传"
    assert _should_auto_upload(AUTO_UPLOAD_AUTO, "gpt-6-sol") is False, "非方舟系在「自动」下不该上传"
    assert _should_auto_upload(AUTO_UPLOAD_ALWAYS, "gpt-6-sol") is True, "「总是上传」不看模型"
    assert _should_auto_upload(AUTO_UPLOAD_NEVER, ark) is False, "「不上传」必须拦住"
    print("  [ok] 自动上传策略：自动只对 URL-only 模型生效")


def check_dedup():
    from comfy_draftbench.draftbench.cos import ensure_object

    data = b"\x00" * 2048 + b"draftbench"
    first = ensure_object(data, ".mp4", "draftbench/_test")
    second = ensure_object(data, ".mp4", "draftbench/_test")
    assert first == second, f"同一份字节应该得到同一个地址：{first} / {second}"
    assert _alive(first) == 200, first
    other = ensure_object(data + b"x", ".mp4", "draftbench/_test")
    assert other != first, "内容变了地址必须变"
    print("  [ok] 内容哈希去重：同字节同地址，复跑不重复上传")


def main():
    pkg = load_package()
    print("配置与签名工具：")
    check_config_precedence()
    check_content_type()
    check_uri_path()
    print("\n节点行为：")
    check_empty_raises(pkg)
    check_auto_upload_policy()
    check_live_upload(pkg)
    check_dedup()
    print("\n上传节点自检通过。")


if __name__ == "__main__":
    main()