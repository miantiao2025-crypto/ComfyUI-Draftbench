"""用量（token）解析。

三家的 `usage` 字段形态都不一样，这里统一成一行中文日志，只做展示、不做计费推算：

- 文本（OpenAI 兼容）：``{"prompt_tokens": 7860, "completion_tokens": 1662, "total_tokens": 9522}``
- 图像（gpt-image 系）：``{"input_tokens": 123, "output_tokens": 456, "total_tokens": 579}``
- 图像（方舟 Seedream，按张计费不给 token）：``{"output": {"image_1_5k_count": 1}}``
- 视频（方舟 Seedance）：``{"output": {"video_tokens": 260100}}``

网关不返回 usage 时返回空串，调用方直接跳过、不要打印「用量：无」这种噪音。
"""

from __future__ import annotations

import re
from typing import Any

# 字段名 → 中文标签。用 endswith 匹配，能吃到 `usage.output.video_tokens` 这类嵌套键
_LABELS: tuple[tuple[str, str], ...] = (
    ("prompt_tokens", "输入"),
    ("input_tokens", "输入"),
    ("cached_tokens", "缓存命中"),
    ("completion_tokens", "输出"),
    ("output_tokens", "输出"),
    ("reasoning_tokens", "推理"),
    ("image_tokens", "图像"),
    ("video_tokens", "视频"),
    ("audio_tokens", "音频"),
    ("total_tokens", "合计"),
)

# 合并用的备用标签（嵌套 details 里常出现同名键，只取第一次出现的值）
_TOTAL = "合计"

# 方舟图片按张计费：image_1_5k_count / image_2k_count / image_4k_count
_COUNT_RE = re.compile(r"^image_?(\d+(?:_\d+)?)k_count$")


def _label_of(key: str) -> str:
    low = key.lower()
    for suffix, label in _LABELS:
        if low == suffix or low.endswith("_" + suffix):
            return label
    return ""


def _count_label(key: str) -> str:
    """`image_1_5k_count` → `1.5K 图`；不是按张计费的字段返回空串。"""
    low = key.strip().lower()
    match = _COUNT_RE.match(low)
    if match:
        return f"{match.group(1).replace('_', '.')}K 图"
    if low in ("image_count", "images"):
        return "图像"
    return ""


def _collect(node: Any, out: list[tuple[str, int]], seen: set[str], counts: list[tuple[str, int]]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)):
                if not value:
                    continue  # details 里常带一堆 0 的分项，打出来是噪音
                count_label = _count_label(str(key))
                if count_label:
                    if count_label not in seen:
                        seen.add(count_label)
                        counts.append((count_label, int(value)))
                    continue
                label = _label_of(str(key))
                if label and label not in seen:
                    seen.add(label)
                    out.append((label, int(value)))
            elif isinstance(value, (dict, list)):
                _collect(value, out, seen, counts)
    elif isinstance(node, list):
        for item in node:
            _collect(item, out, seen, counts)


def format_usage(usage: Any) -> str:
    """把 usage 字典整理成 `输入 7,860 · 输出 1,662 · 合计 9,522 tokens`。

    Seedream 这类按张计费的模型只给 `image_1_5k_count`，会输出 `1.5K 图 1 张`。
    没有可识别字段时返回空串。
    """
    if not isinstance(usage, dict) or not usage:
        return ""

    items: list[tuple[str, int]] = []
    counts: list[tuple[str, int]] = []
    _collect(usage, items, set(), counts)

    parts: list[str] = []
    if items:
        labels = {label for label, _ in items}
        if _TOTAL not in labels:
            both = [value for label, value in items if label in ("输入", "输出")]
            if len(both) == 2:
                items.append((_TOTAL, sum(both)))

        # 合计永远排最后，读起来顺
        items.sort(key=lambda kv: kv[0] == _TOTAL)
        parts.append(" · ".join(f"{label} {value:,}" for label, value in items) + " tokens")
    if counts:
        parts.append(" · ".join(f"{label} {value} 张" for label, value in counts))

    return " · ".join(parts)


def usage_line(usage: Any, kind: str = "") -> str:
    """带节点类型前缀的完整日志文本；没有用量时返回空串。"""
    body = format_usage(usage)
    if not body:
        return ""
    return f"用量（{kind}）：{body}" if kind else f"用量：{body}"