"""「Key名称」下拉的数据来源（v2.1.0）。

配置节点的「Key名称」是个原生 COMBO 控件，候选值来自密钥文件里的命名条目。
ComfyUI 的队列校验会重新调用 INPUT_TYPES()，所以这里和节点用的是同一个函数，
两边看到的候选永远一致。前端额外用这条只读路由在不刷新页面的前提下同步候选：

    GET /draftbench/keys
    → {"options": ["（不按名称）", "主网关"], "entries": {"主网关": {...}}, "files": [...]}
"""

from __future__ import annotations

import os

from .config import key_file_candidates, key_name_options, load_key_entries

ROUTE_PATH = "/draftbench/keys"


def payload(explicit: str = "") -> dict:
    entries = {}
    for entry in load_key_entries(explicit):
        if not entry.name:
            continue
        entries[entry.name] = {
            "base_url": entry.base_url,
            "has_key": bool(entry.api_key),
            "source": entry.source,
        }
    files = [p for p in key_file_candidates(explicit) if os.path.isfile(p)]
    return {"options": key_name_options(explicit), "entries": entries, "files": files}


def register_routes() -> bool:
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
    async def draftbench_key_names(request):
        explicit = request.rel_url.query.get("file", "")
        return web.json_response(payload(explicit), headers={"Cache-Control": "no-store"})

    return True