"""端到端联调：起一个本地假网关，把三个 API 节点真实跑一遍（不联网、不烧钱）。

用法：
    python tests/mock_test.py "I:/ComfyUI/ComfyUI"
"""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import os
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDS: list[dict] = []


# ---------------------------------------------------------------- 假素材
def make_png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (32, 24), (120, 200, 160)).save(buf, format="PNG")
    return buf.getvalue()


def make_mp4() -> bytes:
    import av
    import numpy as np

    buf = io.BytesIO()
    container = av.open(buf, mode="w", format="mp4")
    stream = container.add_stream("libx264", rate=10)
    stream.width, stream.height, stream.pix_fmt = 32, 24, "yuv420p"
    for i in range(10):
        arr = np.full((24, 32, 3), 40 + i * 15, dtype=np.uint8)
        for packet in stream.encode(av.VideoFrame.from_ndarray(arr, format="rgb24")):
            container.mux(packet)
    container.mux(stream.encode())
    container.close()
    return buf.getvalue()


PNG = make_png()
MP4 = make_mp4()


# ---------------------------------------------------------------- 假网关
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    poll_count = 0
    edit_submits = 0
    img_polls = 0

    def log_message(self, *args):  # 静音
        pass

    def _json(self, obj, status=200):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _raw(self, data, ctype="application/octet-stream"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        RECORDS.append({"method": "GET", "path": self.path})
        base = f"http://127.0.0.1:{self.server.server_port}"
        if self.path == "/files/out.mp4":
            return self._raw(MP4, "video/mp4")
        if self.path == "/files/out.png":
            return self._raw(PNG, "image/png")
        if self.path == "/v1/tasks/img_task_1":
            # 模拟方舟 seedream 的异步图片任务：先 processing，再 completed + data[].url
            Handler.img_polls += 1
            if Handler.img_polls == 1:
                return self._json({"id": "img_task_1", "status": "processing"})
            return self._json({
                "id": "img_task_1",
                "status": "completed",
                "data": [{"url": f"{base}/files/out.png", "size": "1024x1024"}],
                "usage": {"output": {"image_1_5k_count": 1}},
            })
        if self.path.endswith("/content"):
            return self._raw(MP4, "video/mp4")
        if self.path == "/v1/videos/generations/task_sora":
            # 第一次返回进行中，之后返回完成但不带地址，逼节点回落到 content 端点
            Handler.poll_count += 1
            if Handler.poll_count == 1:
                return self._json({"id": "task_sora", "status": "in_progress", "progress": 60})
            return self._json({"id": "task_sora", "status": "completed", "progress": 100})
        if self.path == "/v1/videos/tasks/tp_1":
            return self._json({"code": 0, "data": {"task_status": "succeed", "task_result": {"videos": [{"url": f"{base}/files/out.mp4"}]}}})
        if self.path.startswith("/v1/videos/edit_gate/"):
            task_id = self.path.rsplit("/", 1)[-1]
            if task_id.endswith("_1"):
                # v2.8.2：模拟上游把任务判成视频编辑，要求 duration=-1
                return self._json({
                    "id": task_id,
                    "status": "failed",
                    "error": {"message": "The parameter `duration` specified in the request is not valid. Seedance identified your task as video editing based on your prompt. Issues: [0] `duration` must be -1."},
                })
            return self._json({"id": task_id, "status": "completed", "url": f"{base}/files/out.mp4"})
        return self._json({"error": {"message": "not found"}}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        record = {"method": "POST", "path": self.path, "ctype": self.headers.get("Content-Type", ""), "size": len(body)}
        if "multipart/form-data" in record["ctype"]:
            record["body_head"] = body[:8000].decode("utf-8", "ignore")
        try:
            record["json"] = json.loads(body) if "json" in record["ctype"] else None
        except Exception:
            record["json"] = None
        RECORDS.append(record)
        base = f"http://127.0.0.1:{self.server.server_port}"

        if self.path == "/v1/chat/completions":
            return self._json({
                "id": "chat_1",
                "choices": [{"message": {"role": "assistant", "content": "这是假模型返回的文案。"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 8},
            })
        if self.path in ("/v1/images/generations", "/v1/images/edits"):
            # 模拟「只收 JSON」的网关：multipart 直接按文本解析失败
            if "fake-jsononly" in body.decode("latin-1") and "multipart/form-data" in record["ctype"]:
                return self._json({"error": {"message": "Request body must be valid UTF-8"}}, 400)
            payload = record["json"] or {}
            if payload.get("model") == "fake-async":
                # 任务回执：没有 data，只有 id/status/poll_url
                return self._json({"id": "img_task_1", "status": "pending", "poll_url": "/v1/tasks/img_task_1"})
            if payload.get("model") == "fake-quota":
                # 实测原文：额度 / 透支上限不够时网关用 403 挡回来，看着像「没权限」
                return self._json({
                    "error": {"type": "permission_error",
                              "message": "Access to model 'doubao-seedream-5-5-261028' is denied by policy 'Overdraft limit exceeded'"}
                }, 403)
            if payload.get("model") == "fake-qualitygate" and "quality" in payload:
                # 方舟 seedream 拒收 quality 时的原话
                return self._json({
                    "error": {"type": "invalid_request_error", "code": "invalid_parameter",
                              "message": "Invalid image parameters for the selected model"}
                }, 400)
            return self._json({"data": [{"b64_json": base64.b64encode(PNG).decode()}]})
        if self.path == "/v1/videos/generations":
            return self._json({"id": "task_sora", "status": "queued"})
        if self.path == "/v1/videos/no_route":
            # 统一网关「这套参数没有对应后端」的原话；节点应翻成中文再抛
            return self._json({
                "error": {"message": "No verified route supports the requested video parameters"}
            }, 400)
        if self.path == "/v1/videos/drop_params":
            # 模拟只认 ratio、不认 fps / size 的模型（实测 MiniMax-H3-i2v 就是这样）
            payload = record["json"] or {}
            if "fps" in payload or "size" in payload:
                return self._json({
                    "error": {"message": "No verified route supports the requested video parameters"}
                }, 400)
            return self._json({"data": [{"url": f"{base}/files/out.mp4"}]})
        if self.path == "/v1/videos/edit_gate":
            Handler.edit_submits += 1
            return self._json({"id": f"task_edit_{Handler.edit_submits}", "status": "queued"})
        if self.path == "/v1/videos/tasks":
            return self._json({"code": 0, "data": {"task_id": "tp_1", "task_status": "submitted"}})
        if self.path == "/v1/videos/sync":
            return self._json({"data": [{"url": f"{base}/files/out.mp4"}]})
        return self._json({"error": {"message": "not found"}}, 404)


def load_package():
    spec = importlib.util.spec_from_file_location(
        "comfy_draftbench", os.path.join(PKG_DIR, "__init__.py"), submodule_search_locations=[PKG_DIR]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["comfy_draftbench"] = module
    spec.loader.exec_module(module)
    return module


def main():
    if len(sys.argv) > 1:
        sys.path.insert(0, sys.argv[1])

    import tempfile

    import torch

    # 兼容性记忆写到临时目录，避免污染真实安装里攒下的学习结果
    state_dir = tempfile.mkdtemp(prefix="draftbench_state_")
    os.environ["DRAFTBENCH_STATE_DIR"] = state_dir

    pkg = load_package()
    cfg = pkg.NODE_CLASS_MAPPINGS["DraftbenchConfig"]()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"假网关已启动：http://127.0.0.1:{port}")

    try:
        api_config = cfg.build(f"http://127.0.0.1:{port}/v1", api_key="sk-smoke-0001")[0]

        # ---- 节点 2：文本（带图像 + 视频） ----
        text_node = pkg.NODE_CLASS_MAPPINGS["DraftbenchText"]()
        image = torch.rand(1, 32, 32, 3)
        out = text_node.generate(
            api_config, prompt="描述这张图", model="fake-chat",
            system_prompt="你是文案助手", image=image, video_path="", max_tokens=128,
        )
        text = out["result"][0]
        assert "假模型" in text, text
        sent = next(r for r in RECORDS if r["path"] == "/v1/chat/completions")["json"]
        parts = sent["messages"][-1]["content"]
        assert sent["messages"][0]["role"] == "system"
        assert any(p["type"] == "image_url" for p in parts), "图像未进入多模态 parts"
        assert any(p["type"] == "text" for p in parts)
        print(f"  [ok] 文本节点（多模态 messages）→ {text}")

        # ---- 节点 3：图像（纯文生图） ----
        img_node = pkg.NODE_CLASS_MAPPINGS["DraftbenchImage"]()
        out = img_node.generate(api_config, "一只猫", "fake-image", size="512x512", n=2)
        tensor, info, mask = out["result"]
        assert tuple(tensor.shape) == (1, 24, 32, 3), tensor.shape
        assert tuple(mask.shape) == (1, 24, 32), mask.shape
        assert float(mask.min()) == 1.0, "没有 alpha 时蒙版应为全不透明"
        assert out["ui"]["images"], "缺少预览图"
        print(f"  [ok] 图像节点（generations）→ {tuple(tensor.shape)}")

        # ---- 节点 3：透明背景开关（发 background + output_format） ----
        RECORDS.clear()
        img_node.generate(api_config, "透明底的图标", "fake-image", size="512x512", transparent=True)
        sent = RECORDS[-1]["json"]
        assert sent.get("background") == "transparent", sent.get("background")
        assert sent.get("output_format") == "png", sent.get("output_format")
        print("  [ok] 图像节点（透明背景开关 → background=transparent + output_format=png）")

        # ---- 节点 3：图像（参考图，走 multipart） ----
        out = img_node.generate(api_config, "改成素描", "fake-image", image=image)
        ref = next(r for r in RECORDS if r["path"] == "/v1/images/edits")
        assert "multipart/form-data" in ref["ctype"], ref["ctype"]
        assert ref["size"] > 100
        print("  [ok] 图像节点（edits / multipart 上传参考图）")

        # ---- 节点 3：多路图像（动态接入点会以 kwargs 传入） ----
        second = torch.rand(1, 48, 64, 3)  # 尺寸不同，验证归一化
        img_node.generate(api_config, "融合两张参考图", "fake-image", image=image, image_2=second, image_3=image)
        last_edits = [r for r in RECORDS if r["path"] == "/v1/images/edits"][-1]
        head = last_edits.get("body_head", "")
        assert "input_2.png" in head, "第三路图像未随 multipart 上传"
        assert "image[]" in head, "多图时应使用 image[] 字段"
        print("  [ok] 图像节点（3 路图像动态接入点合并上传）")

        # ---- 节点 3：图像（网关拒收 multipart → 自动退回 JSON + base64） ----
        RECORDS.clear()
        out = img_node.generate(
            api_config, "改成素描", "fake-jsononly", image=image, image_2=image,
        )
        assert tuple(out["result"][0].shape)[0] == 1, out["result"][0].shape
        edits = [r for r in RECORDS if r["path"] == "/v1/images/edits"]
        assert len(edits) == 2, f"应有一次 multipart 加一次 JSON 重试，实际 {len(edits)} 次"
        assert "multipart/form-data" in edits[0]["ctype"]
        assert edits[1]["json"] is not None, "重试没有走 JSON"
        imgs = edits[1]["json"]["image"]
        assert isinstance(imgs, list) and len(imgs) == 2, f"多图应放进 image 数组：{type(imgs)}"
        assert all(str(u).startswith("data:image/") for u in imgs), "参考图未以 data URI 发送"
        assert "images" not in edits[1]["json"], "多图时不能额外发 images 字段（网关会 400）"
        print("  [ok] 图像节点（multipart 被拒 → JSON + base64 自动回退）")

        # ---- 节点 3 追加：同一网关第二次请求不再尝试 multipart（记忆生效） ----
        RECORDS.clear()
        out = img_node.generate(
            api_config, "再改一次", "fake-jsononly", image=image, image_2=image,
        )
        assert tuple(out["result"][0].shape)[0] == 1, out["result"][0].shape
        edits = [r for r in RECORDS if r["path"] == "/v1/images/edits"]
        assert len(edits) == 1, f"记忆生效后应只发一次请求，实际 {len(edits)} 次"
        assert "multipart/form-data" not in edits[0]["ctype"], "仍在先试 multipart"
        assert edits[0]["json"] is not None
        print("  [ok] 图像节点（网关拒收 multipart 已被记住，第二次直接走 JSON）")

        # ---- 节点 3：异步任务回执（seedream 类）→ 自动轮询 /tasks/{id} 取图 ----
        RECORDS.clear()
        Handler.img_polls = 0
        out = img_node.generate(api_config, "一只猫", "fake-async", size="512x512")
        assert tuple(out["result"][0].shape)[0] == 1, out["result"][0].shape
        polls = [r for r in RECORDS if r["method"] == "GET" and r["path"] == "/v1/tasks/img_task_1"]
        assert len(polls) == 2, f"应轮询两次直到 completed，实际 {len(polls)} 次"
        assert out["result"][1].startswith("http://"), out["result"][1]
        print("  [ok] 图像节点（异步任务回执 → 轮询 /tasks 取图）")

        # ---- 节点 3：模型拒收 quality（seedream 原话）→ 精简参数自动重试 ----
        RECORDS.clear()
        out = img_node.generate(api_config, "一只猫", "fake-qualitygate", size="512x512", quality="high")
        assert tuple(out["result"][0].shape)[0] == 1, out["result"][0].shape
        gens = [r for r in RECORDS if r["path"] in ("/v1/images/generations", "/v1/images/edits")]
        assert len(gens) == 2, f"应有一次失败加一次精简重试，实际 {len(gens)} 次"
        assert gens[0]["json"].get("quality") == "high", gens[0]["json"].get("quality")
        assert "quality" not in gens[1]["json"], f"重试时 quality 应被摘掉：{gens[1]['json']}"
        print("  [ok] 图像节点（Invalid image parameters → 摘掉 quality 重试）")

        # ---- v2.19.3：额度不足的 403 要翻成人话，别让人以为是参数或权限问题 ----
        RECORDS.clear()
        try:
            img_node.generate(api_config, "一只猫", "fake-quota", size="512x512")
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            assert "额度" in msg, f"额度类 403 应翻成中文：{msg}"
            assert "Overdraft limit exceeded" in msg, f"要保留网关原文便于核对：{msg}"
            assert "降分辨率" in msg, f"要说明这不是调参能解决的：{msg}"
        else:
            raise AssertionError("额度不足时应抛错，不能静默返回")
        print("  [ok] 图像节点（403 额度不足 → 中文说明并指向账户侧）")

        # ---- 节点 4：视频（openai_sora：提交→轮询→content） ----
        vid_node = pkg.NODE_CLASS_MAPPINGS["DraftbenchVideo"]()
        prefix_dir = "_draftbench_test"
        out = vid_node.generate(
            api_config, "海浪拍岸", "fake-video", duration=4, size="1280x720",
            api_style="openai_sora", poll_interval=1, max_wait=60,
            filename_prefix=f"{prefix_dir}/video",
        )
        video_obj, path = out["result"]
        assert os.path.exists(path) and os.path.getsize(path) > 100, path
        assert not isinstance(video_obj, str), "未能构造原生 VIDEO 对象"
        assert any(r["path"].endswith("/content") for r in RECORDS), "未回落到 content 端点"
        sent = next(r for r in RECORDS if r["path"] == "/v1/videos/generations")["json"]
        assert sent["seconds"] == 4 and sent["duration"] == 4, f"时长字段应同时发送 seconds 与 duration：{sent.get('seconds')}/{sent.get('duration')}"
        assert sent.get("ratio") == "16:9", f"完整参数模式也要带 ratio，否则比例会被忽略：{sent.get('ratio')}"
        print(f"  [ok] 视频节点（openai_sora 全流程）→ {os.path.basename(path)}")

        # ---- 节点 4：视频（task_poll） ----
        out = vid_node.generate(
            api_config, "海浪拍岸", "fake-video", api_style="task_poll",
            submit_path="/videos/tasks", query_path="/videos/tasks/{task_id}",
            poll_interval=1, max_wait=60, filename_prefix=f"{prefix_dir}/poll",
        )
        assert os.path.exists(out["result"][1])
        print("  [ok] 视频节点（task_poll 轮询）")

        # ---- 节点 4：视频（sync） ----
        out = vid_node.generate(
            api_config, "海浪拍岸", "fake-video", api_style="sync",
            submit_path="/videos/sync", filename_prefix=f"{prefix_dir}/sync",
        )
        assert os.path.exists(out["result"][1])
        print("  [ok] 视频节点（sync 直返地址）")

        # ---- 节点 4：视频（多图 / 多视频 / 多音频 → content 数组） ----
        audio = {"waveform": torch.zeros(1, 1, 8000), "sample_rate": 8000}
        RECORDS.clear()
        out = vid_node.generate(
            api_config, "镜头缓慢推进", "fake-video", api_style="sync", submit_path="/videos/sync",
            image=image, image_2=image, first_frame=image, last_frame=image,
            video_path=path, audio=audio, audio_2=audio,
            aspect="9:16", size="720p", generate_audio=False,
            filename_prefix=f"{prefix_dir}/multimedia",
        )
        assert os.path.exists(out["result"][1])
        sent = RECORDS[0]["json"]
        assert "content" in sent, "方舟格式应使用 content 数组"
        assert "prompt" not in sent, "content 模式下不应再发 prompt 字段"
        roles = [item.get("role") for item in sent["content"] if item["type"] != "text"]
        assert roles.count("first_frame") == 1, roles
        assert roles.count("last_frame") == 1, roles
        assert roles.count("reference_image") == 2, f"两路参考图应合并为 reference_image：{roles}"
        assert roles.count("reference_video") == 1, roles
        assert roles.count("reference_audio") == 2, roles
        assert sent["size"] == "720x1280", sent.get("size")
        assert sent["generate_audio"] is False
        print(f"  [ok] 视频节点（多图/多视频/多音频 → content 数组，{len(roles)} 个媒体项）")

        # ---- 节点 4：视频（模型后缀决定素材角色，r2v 只认 reference_image） ----
        RECORDS.clear()
        vid_node.generate(
            api_config, "参考这张图的风格", "doubao-seedance-2-5-flash-r2v", api_style="sync",
            submit_path="/videos/sync", image=image, aspect="9:16", size="720p",
            filename_prefix=f"{prefix_dir}/r2v",
        )
        sent = RECORDS[0]["json"]
        roles = [item.get("role") for item in sent["content"] if item["type"] != "text"]
        assert roles == ["reference_image"], f"r2v 模型应只发 reference_image：{roles}"
        print("  [ok] 视频节点（-r2v 单图按 reference_image 提交，不再误发 first_frame）")

        # ---- 节点 4：提示词框里的 @ 引用（规范化 + 悬空不吞掉） ----
        RECORDS.clear()
        vid_node.generate(
            api_config, "@image1 的构图，@图7 不存在", "fake-video", api_style="sync",
            submit_path="/videos/sync", image=image, image_2=image,
            filename_prefix=f"{prefix_dir}/mention",
        )
        sent = RECORDS[0]["json"]
        text_item = [i for i in sent["content"] if i["type"] == "text"][0]["text"]
        assert text_item.startswith("@图1 的构图"), text_item
        assert "@图7" in text_item, "悬空引用不应被删掉"
        print("  [ok] 视频节点（提示词 @ 引用：别名规范化，悬空保留）")

        RECORDS.clear()
        vid_node.generate(
            api_config, "首帧到尾帧", "doubao-seedance-2-5-i2v", api_style="sync",
            submit_path="/videos/sync", image=image, image_2=image, image_3=image,
            filename_prefix=f"{prefix_dir}/i2v",
        )
        sent = RECORDS[0]["json"]
        roles = [item.get("role") for item in sent["content"] if item["type"] != "text"]
        assert roles == ["first_frame", "last_frame"], f"i2v 只应发首尾帧：{roles}"
        print("  [ok] 视频节点（-i2v 三图只取首尾帧，多余素材被忽略）")

        RECORDS.clear()
        vid_node.generate(
            api_config, "纯文本生成", "doubao-seedance-2-5-t2v", api_style="sync",
            submit_path="/videos/sync", image=image,
            filename_prefix=f"{prefix_dir}/t2v",
        )
        sent = RECORDS[0]["json"]
        kinds = [item["type"] for item in sent["content"]]
        assert kinds == ["text"], f"t2v 不应带任何素材：{kinds}"
        print("  [ok] 视频节点（-t2v 自动丢弃素材，避免必然 400）")

        # ---- 节点 4：方舟系只收公网 URL：本地视频提前拦下，填了 URL 就按 URL 发 ----
        RECORDS.clear()
        try:
            vid_node.generate(
                api_config, "参考这段运镜", "doubao-seedance-2-5-flash-r2v", api_style="sync",
                submit_path="/videos/sync", video_path=path, auto_upload="不上传",
                filename_prefix=f"{prefix_dir}/url_guard",
            )
        except ValueError as exc:
            assert "web url" in str(exc), str(exc)
        else:
            raise AssertionError("本地视频配方舟模型时应提交前拦下")
        assert not RECORDS, "被拦下的请求不应该真的发出去"
        print("  [ok] 视频节点（方舟系 + 本地视频 → 提交前拦下，不浪费一次任务）")

        # ---- v2.8.1：本地视频自动转公网 URL（打桩 ensure_object，不联网） ----
        import comfy_draftbench.nodes.video_node as vmod

        original_ensure = vmod.ensure_object
        vmod.ensure_object = lambda data, ext, folder="draftbench/ref": f"https://cos.example.com/ref/{len(data)}{ext}"
        try:
            RECORDS.clear()
            vid_node.generate(
                api_config, "参考这段运镜", "doubao-seedance-2-5-flash-r2v", api_style="sync",
                submit_path="/videos/sync", video_path=path, auto_upload="自动（方舟系才传）",
                filename_prefix=f"{prefix_dir}/auto_upload",
            )
        finally:
            vmod.ensure_object = original_ensure
        sent = RECORDS[0]["json"]
        videos = [item["video_url"]["url"] for item in sent["content"] if item.get("type") == "video_url"]
        assert len(videos) == 1 and videos[0].startswith("https://cos.example.com/ref/"), f"应换成上传后的公网地址：{videos}"
        print("  [ok] 视频节点（本地视频自动上传，URL 直接进 content）")

        RECORDS.clear()
        vid_node.generate(
            api_config, "参考这段运镜", "gpt-6-sol", api_style="sync",
            submit_path="/videos/sync", video_path=path,
            filename_prefix=f"{prefix_dir}/no_upload",
        )
        sent = RECORDS[0]["json"]
        videos = [item["video_url"]["url"] for item in sent["content"] if item.get("type") == "video_url"]
        assert videos and videos[0].startswith("data:video/mp4;base64,"), f"非方舟系在「自动」下应保持 base64：{videos[:1]}"
        print("  [ok] 视频节点（非 URL-only 模型在「自动」下不改走上传）")

        # ---- v2.8.2：上游判成「视频编辑」→ duration 必须 -1，自动重提一次 ----
        RECORDS.clear()
        Handler.edit_submits = 0
        vid_node.generate(
            api_config, "把参考视频改成傍晚的光线", "doubao-seedance-2-5-flash-261115-r2v",
            api_style="openai_sora", submit_path="/videos/edit_gate",
            query_path="/videos/edit_gate/{task_id}", poll_interval=0,
            video_urls="https://cdn.example.com/a.mp4", duration=10,
            filename_prefix=f"{prefix_dir}/edit_retry",
        )
        posts = [r for r in RECORDS if r["method"] == "POST" and r["path"] == "/v1/videos/edit_gate"]
        assert len(posts) == 2, f"失败后应重提一次，实际提交 {len(posts)} 次"
        assert posts[0]["json"].get("duration") == 10, posts[0]["json"].get("duration")
        assert posts[1]["json"].get("duration") == -1, f"重提时应改成 -1：{posts[1]['json'].get('duration')}"
        assert "seconds" not in posts[1]["json"], "duration<0 时不应再发 seconds"
        print("  [ok] 视频节点（视频编辑类任务自动改 duration=-1 重试）")

        RECORDS.clear()
        vid_node.generate(
            api_config, "参考这段运镜", "doubao-seedance-2-5-flash-r2v", api_style="sync",
            submit_path="/videos/sync",
            video_urls="https://cdn.example.com/a.mp4\nhttps://cdn.example.com/b.mp4",
            audio_urls="https://cdn.example.com/bgm.mp3",
            image=image,
            filename_prefix=f"{prefix_dir}/urls",
        )
        sent = RECORDS[0]["json"]
        items = [i for i in sent["content"] if i["type"] != "text"]
        videos = [i for i in items if i["type"] == "video_url"]
        audios = [i for i in items if i["type"] == "audio_url"]
        assert len(videos) == 2 and videos[0]["video_url"]["url"] == "https://cdn.example.com/a.mp4", videos
        assert len(audios) == 1 and audios[0]["audio_url"]["url"].endswith("bgm.mp3"), audios
        assert all("data:" not in v["video_url"]["url"] for v in videos), "不应再发 base64"
        print("  [ok] 视频节点（视频URL / 音频URL 按行解析并按序提交）")

        # ---- 节点 4：视频（方舟 Seedance 参数模式） ----
        RECORDS.clear()
        vid_node.generate(
            api_config, "镜头推进", "doubao-seedance-2-0", api_style="sync",
            submit_path="/videos/sync", payload_mode="方舟 Seedance",
            aspect="16:9", size="1080p", duration=8, generate_audio=True,
            filename_prefix=f"{prefix_dir}/ark",
        )
        sent = RECORDS[0]["json"]
        assert sent["ratio"] == "16:9" and sent["resolution"] == "1080p", sent
        assert "size" not in sent and "fps" not in sent, "方舟模式不应发送像素尺寸与帧率"
        assert sent["duration"] == 8 and sent["generate_audio"] is True
        print("  [ok] 视频节点（方舟 Seedance：ratio + resolution + generate_audio）")

        # ---- v2.19.1：网关 400「没有对应后端」要翻成人话，并点明这次发的参数 ----
        RECORDS.clear()
        try:
            vid_node.generate(
                api_config, "镜头推进", "MiniMax-H3-i2v", api_style="openai_sora",
                submit_path="/videos/no_route",
                query_path="/videos/no_route/{task_id}", poll_interval=0,
                aspect="16:9", size="2k", duration=5,
                filename_prefix=f"{prefix_dir}/no_route",
            )
        except RuntimeError as exc:
            msg = str(exc)
            assert "网关拒收这组视频参数" in msg, msg
            assert "MiniMax-H3-i2v" in msg and "2k" in msg and "2560x1440" in msg, msg
            assert "1080p" in msg, "应给出可执行的降档建议"
        else:
            raise AssertionError("网关 400 时应抛错，不能静默")
        print("  [ok] 视频节点（网关「无对应后端」翻成中文并附带参数与建议）")

        # ---- v2.19.2：只认 ratio 的模型，自动剔掉 fps / size 后跑通 ----
        RECORDS.clear()
        vid_node.generate(
            api_config, "镜头推进", "MiniMax-H3-i2v", api_style="sync",
            submit_path="/videos/drop_params",
            aspect="16:9", size="1080p", fps=24, duration=5,
            filename_prefix=f"{prefix_dir}/drop_params",
        )
        posts = [r for r in RECORDS if r["path"] == "/v1/videos/drop_params"]
        assert len(posts) == 3, f"应提交 3 次（原样 → 剔 fps → 剔 size），实际 {len(posts)}"
        assert "fps" in posts[0]["json"] and "size" in posts[0]["json"], posts[0]["json"]
        assert "fps" not in posts[1]["json"] and "size" in posts[1]["json"], "第二版应先剔 fps"
        assert "fps" not in posts[2]["json"] and "size" not in posts[2]["json"], "第三版应连 size 一起剔"
        assert posts[2]["json"].get("ratio") == "16:9", "只认比例时 ratio 必须留着"
        print("  [ok] 视频节点（无对应后端：自动剔 fps / size 后重试成功）")

        # ---- 节点 7：设计稿导出（PSD / AI，输出节点） ----
        export_node = pkg.NODE_CLASS_MAPPINGS["DraftbenchExport"]()
        assert getattr(pkg.NODE_CLASS_MAPPINGS["DraftbenchExport"], "OUTPUT_NODE", False) is True, (
            "导出节点必须是输出节点"
        )
        exp_out = export_node.export(
            image, filename_prefix=f"{prefix_dir}/design", mask=None, save_psd=True, save_ai=True
        )
        paths = exp_out["result"][0].splitlines()
        assert len(paths) == 2, paths
        assert paths[0].endswith(".psd") and paths[1].endswith(".ai"), paths
        for path in paths:
            assert os.path.exists(path) and os.path.getsize(path) > 1000, path

        # v1.5.14：ui 里要带上下载条目，前端「下载 PSD / 下载 AI」按钮靠它
        files = exp_out["ui"].get("draftbench_files") or []
        assert len(files) == 2, files
        assert [f["format"] for f in files] == ["psd", "ai"], files
        assert all(f["type"] == "output" for f in files), files
        assert all(f["size_mb"] >= 0 for f in files), files
        assert [f["filename"] for f in files] == [os.path.basename(p) for p in paths], files
        from comfy_draftbench.draftbench.download import resolve_output_file

        for entry in files:
            resolved = resolve_output_file(entry["filename"], entry["subfolder"], entry["type"])
            assert os.path.exists(resolved), resolved
            assert os.path.basename(resolved) == entry["filename"], resolved
        print("  [ok] 设计稿导出（PSD + AI 落盘 + 下载条目可被 resolve_output_file 解析）")

        # 清理测试产物
        try:
            import folder_paths

            out_dir = folder_paths.get_output_directory()
        except Exception:
            out_dir = os.path.join(os.getcwd(), "output")
        for candidate in (
            os.path.join(out_dir, prefix_dir),
            os.path.join(PKG_DIR, "output", prefix_dir),
        ):
            if os.path.isdir(candidate):
                shutil.rmtree(candidate, ignore_errors=True)
        shutil.rmtree(state_dir, ignore_errors=True)

    finally:
        server.shutdown()

    print("\n端到端联调全部通过。")


if __name__ == "__main__":
    main()