"""异构响应的深度解析。

中转站的返回结构千差万别，同一家不同模型也不一致，所以这里不做强 schema 校验，
而是按「候选键名 + 广度优先搜索」取第一个命中项。用户仍可用 extra_body、
或在节点里改 endpoint，来适配更特殊的协议。
"""

from __future__ import annotations

from collections import deque
from typing import Any, Iterable, Optional

# 任务 ID 的候选键
_ID_KEYS = ("task_id", "taskid", "request_id", "requestid", "job_id", "jobid", "id", "taskId")

# 视频 / 图片地址的候选键
_URL_KEYS = (
    "video_url", "videourl", "video", "url", "file_url", "fileurl",
    "output_url", "download_url", "downloadurl", "result_url", "src", "mp4", "gif",
)

# 状态字段的候选键
_STATUS_KEYS = ("status", "state", "task_status", "taskstatus", "task_state", "phase")


def find_first(obj: Any, keys: Iterable[str], max_depth: int = 10) -> Any:
    """广度优先找第一个非空的候选键值。"""
    keyset = {k.lower() for k in keys}
    queue: deque[tuple[Any, int]] = deque([(obj, 0)])
    while queue:
        cur, depth = queue.popleft()
        if depth > max_depth:
            continue
        if isinstance(cur, dict):
            for k, v in cur.items():
                if isinstance(k, str) and k.lower() in keyset and v not in (None, "", [], {}):
                    return v
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    queue.append((v, depth + 1))
        elif isinstance(cur, list):
            for v in cur[:16]:
                if isinstance(v, (dict, list)):
                    queue.append((v, depth + 1))
    return None


def extract_task_id(resp: Any) -> Optional[str]:
    value = find_first(resp, _ID_KEYS)
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return str(int(value))
    text = str(value).strip()
    return text or None


def extract_status(resp: Any) -> str:
    """归一化成 pending / running / succeeded / failed / unknown。"""
    value = find_first(resp, _STATUS_KEYS)
    if value is None:
        return "unknown"
    text = str(value).strip().lower()

    if text in {"success", "succeeded", "succeed", "completed", "complete", "done", "finished", "ok"}:
        return "succeeded"
    if text in {"fail", "failed", "failure", "error", "cancelled", "canceled", "expired", "rejected"}:
        return "failed"
    if text in {"queued", "pending", "waiting", "submit", "submitted", "created", "not_start"}:
        return "pending"
    if text in {"running", "processing", "in_progress", "inprogress", "generating", "working"}:
        return "running"
    # 数字状态码（部分厂商用 0/1/2/3）
    if text in {"0", "1"}:
        return "pending"
    if text in {"2"}:
        return "running"
    if text in {"3", "4"}:
        return "succeeded"
    return "unknown"


def extract_url(resp: Any) -> Optional[str]:
    """抓取成品地址。data/result/output 里嵌套的列表也能命中。"""
    value = find_first(resp, _URL_KEYS, max_depth=12)
    if value is None:
        return None
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        inner = find_first(value, ("url", "uri", "path", "href"))
        value = inner
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.startswith(("http://", "https://", "data:")):
        return text
    return None


def extract_b64(resp: Any) -> Optional[str]:
    value = find_first(resp, ("b64_json", "b64", "image_base64", "base64", "image"), max_depth=8)
    if isinstance(value, str) and len(value) > 64 and not value.startswith(("http://", "https://")):
        if value.startswith("data:"):
            return value.split(",", 1)[-1]
        return value
    return None


def extract_error(resp: Any) -> str:
    if isinstance(resp, dict):
        for key in ("error", "message", "msg", "detail", "error_message", "fail_reason"):
            val = resp.get(key)
            if isinstance(val, dict):
                for k2 in ("message", "msg"):
                    if val.get(k2):
                        return str(val[k2])
            if isinstance(val, str) and val.strip():
                return val.strip()
    return str(resp)[:500]


def extract_text(resp: Any) -> str:
    """chat/completions 的正文，兼容 message.content 为列表的分段结构。"""
    if not isinstance(resp, dict):
        return ""
    choices = resp.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0] or {}
        msg = first.get("message") or {}
        content = msg.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict):
                    if isinstance(item.get("text"), str):
                        parts.append(item["text"])
                    elif item.get("type") == "output_text" and isinstance(item.get("content"), str):
                        parts.append(item["content"])
                elif isinstance(item, str):
                    parts.append(item)
            return "".join(parts)
        if isinstance(first.get("text"), str):  # completions 老接口
            return first["text"]
    # 少数网关直接给 output / result 字符串
    for key in ("output_text", "response", "output", "result"):
        val = resp.get(key)
        if isinstance(val, str) and val.strip():
            return val
    return ""