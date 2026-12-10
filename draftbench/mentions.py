"""提示词里的 @ 素材引用：统一编号、规范化、校验。

三处提示词框（文本 / 图像 / 视频）共用这套规则，节点本身已经知道接了哪些素材，
所以这里只做两件事：

1. 把 `@image2`、`@图 2`、`@图片2` 这类写法统一成 `@图2`
2. 校验编号是否真的存在，不存在就在日志里点名，而不是把 `@图5` 发给只有 3 张图的模型

支持的记号：
- `@图1` / `@图2`…    参考图（按接点顺序展开）
- `@视频1`…            参考视频
- `@音频1`…            参考音频
- `@文本1`…            接入的文本（仅提示词节点）
- `@首帧` / `@尾帧`    视频节点的首帧、尾帧
"""

from __future__ import annotations

import re

_ALIASES = {
    "图": "图",
    "图片": "图",
    "图像": "图",
    "image": "图",
    "视频": "视频",
    "video": "视频",
    "音频": "音频",
    "audio": "音频",
    "文本": "文本",
    "text": "文本",
    "首帧": "首帧",
    "first_frame": "首帧",
    "尾帧": "尾帧",
    "last_frame": "尾帧",
}

_UNIQUE_KINDS = ("首帧", "尾帧")

_TOKEN_RE = re.compile(
    r"@\s*(图片|图像|视频|音频|文本|首帧|尾帧|图|image|video|audio|text|first_frame|last_frame)"
    r"(?:[\s_]*(\d+))?",
    re.IGNORECASE,
)


def describe(counts: dict[str, int]) -> str:
    parts = [f"{kind} {count}" for kind, count in counts.items() if count]
    return "、".join(parts) if parts else "没有接任何素材"


def resolve(prompt: str, counts: dict[str, int], strict: bool = False):
    """返回 (规范化后的提示词, 命中的记号, 未命中的原始写法)。"""
    used: list[str] = []
    missing: list[str] = []

    def replace(match: re.Match) -> str:
        kind = _ALIASES[match.group(1).lower()]
        index = int(match.group(2) or 1)
        available = counts.get(kind, 0)
        ok = 1 <= index <= available
        if ok:
            token = f"@{kind}" if kind in _UNIQUE_KINDS else f"@{kind}{index}"
            if token not in used:
                used.append(token)
            return token
        raw = match.group(0)
        if raw not in missing:
            missing.append(raw)
        return raw

    text = _TOKEN_RE.sub(replace, prompt or "")

    if missing and strict:
        raise ValueError(
            "提示词里的引用没有对应素材："
            + "、".join(missing)
            + f"（本次实际接入：{describe(counts)}）"
        )
    return text, used, missing


def resolve_with_log(prompt: str, counts: dict[str, int], log, strict: bool = False) -> str:
    """常用形态：解析 + 打一行日志，省得每个节点各写一遍。"""
    text, used, missing = resolve(prompt, counts, strict=strict)
    if used:
        log(f"提示词引用：{' '.join(used)}")
    if missing:
        log(
            f"提示词里的引用没有对应素材：{'、'.join(missing)}"
            f"（本次实际接入：{describe(counts)}），已按原文保留"
        )
    return text