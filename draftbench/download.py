"""把 output 目录里的文件通过浏览器下载下来（v1.5.14）。

「CaiZidong视觉工场 设计稿导出」节点执行后会在 output 下写 .psd / .ai，这两个格式浏览器
不会自己打开，`/view` 也不保证带下载头，所以单独开一条路由：

    GET /draftbench/download?filename=xxx.psd&subfolder=draftbench&type=output

响应头固定 `Content-Disposition: attachment`，点了就是存文件，不会在浏览器里
被当成图片或者空白页打开。
"""

from __future__ import annotations

import os
from urllib.parse import quote

try:
    import folder_paths
except ImportError:  # 单测环境
    folder_paths = None  # type: ignore

ROUTE_PATH = "/draftbench/download"
_ALLOWED_TYPES = ("output",)
_MAX_NAME = 255


def _base_dir(kind: str = "output") -> str:
    if kind not in _ALLOWED_TYPES:
        raise ValueError(f"不支持的目录类型 {kind}，只允许 output")
    if folder_paths is None:
        return os.path.abspath("./output")
    return folder_paths.get_output_directory()


def resolve_output_file(filename: str, subfolder: str = "", kind: str = "output") -> str:
    """(filename, subfolder) → output 目录内的绝对路径。

    只允许 output 目录下的普通文件：文件名里不能带路径分隔符，子目录里不能有
    `..`，解析后（含符号链接）也必须仍在 output 目录内，否则抛 ValueError。
    """
    name = (filename or "").strip()
    if not name:
        raise ValueError("缺少 filename 参数")
    if len(name) > _MAX_NAME:
        raise ValueError("文件名过长")
    if "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError("filename 只能是文件名，不能带路径")

    base = os.path.abspath(_base_dir(kind))
    sub = (subfolder or "").strip().replace("\\", "/").strip("/")
    parts = [p for p in sub.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError("subfolder 不允许包含 ..")

    full = os.path.abspath(os.path.join(base, *parts, name) if parts else os.path.join(base, name))
    real_base = os.path.realpath(base)
    if os.path.commonpath([real_base, os.path.realpath(full)]) != real_base:
        raise ValueError("路径越出了 output 目录")
    if not os.path.isfile(full):
        raise ValueError(f"文件不存在：{os.path.join(sub, name) if sub else name}")
    return full


def content_disposition(path: str) -> str:
    """下载头：ASCII 兜底 + RFC 5987 的 UTF-8 文件名，中文名也不会乱码。"""
    name = os.path.basename(path).replace('"', "")
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace("?", "_")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


def register_routes() -> bool:
    """注册下载路由。不在 ComfyUI 里跑（单测）时静默跳过。"""
    try:
        from aiohttp import web
        from server import PromptServer
    except Exception:
        return False

    try:
        routes = PromptServer.instance.routes
    except Exception:
        return False

    @routes.get(ROUTE_PATH)
    async def draftbench_download(request):
        query = request.rel_url.query
        try:
            path = resolve_output_file(
                query.get("filename", ""),
                query.get("subfolder", ""),
                query.get("type", "output"),
            )
        except ValueError as exc:
            return web.Response(status=404, text=str(exc))
        except Exception as exc:  # 兜底，别把 500 栈丢给浏览器
            return web.Response(status=400, text=f"下载失败：{exc}")

        headers = {
            "Content-Disposition": content_disposition(path),
            "Content-Type": "application/octet-stream",
            "Cache-Control": "no-store",
        }
        return web.FileResponse(path, headers=headers)

    return True


def download_entries(paths, subfolder: str = "", fmt: str = "") -> list:
    """把落盘得到的绝对路径转成前端能直接用的下载条目。"""
    entries = []
    for path in paths:
        try:
            size_mb = os.path.getsize(path) / 1024 / 1024
        except OSError:
            size_mb = 0.0
        entries.append(
            {
                "filename": os.path.basename(path),
                "subfolder": subfolder or "",
                "type": "output",
                "format": (fmt or os.path.splitext(path)[1].lstrip(".")).lower(),
                "size_mb": round(size_mb, 2),
            }
        )
    return entries