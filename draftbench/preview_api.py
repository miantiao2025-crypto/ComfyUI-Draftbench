"""预览节点的面板数据回读路由（v1.5.16）。

预览面板是 DOM 控件，内容不走工作流 JSON 保存。刷新页面、或者重新打开工作流之后，
面板会退回默认提示——即使缓存里的内容还在。所以补一条只读路由：

    GET /draftbench/preview_state?node_id=87

返回该节点上一次真正显示过的 {text, status, images}。前端在节点创建时、以及每次
执行结束后各拉一次，保证面板显示的就是缓存里的东西。
"""

from __future__ import annotations

from . import preview_cache as pv

ROUTE_PATH = "/draftbench/preview_state"


def _last(value) -> str:
    """ui 里的字段是列表；取最后一个（最新一次），兼容纯字符串。"""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value:
        return str(value[-1] if value[-1] is not None else "")
    return ""


def _images(value) -> list:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict) and item.get("filename")]


def preview_state(key: str) -> dict:
    """某个节点上次的面板数据；没有就返回空壳。"""
    key = str(key or "").strip()
    if not key:
        return {"text": "", "status": "", "images": []}

    ui = pv.load_ui(key) or {}
    return {
        "text": _last(ui.get("text")),
        "status": _last(ui.get("draftbench_status")),
        "images": _images(ui.get("images")),
    }


def register_routes() -> bool:
    """注册路由。不在 ComfyUI 里跑（单测）时静默跳过。"""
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
    async def draftbench_preview_state(request):
        node_id = request.rel_url.query.get("node_id", "")
        return web.json_response(preview_state(node_id), headers={"Cache-Control": "no-store"})

    return True