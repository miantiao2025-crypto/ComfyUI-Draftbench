"""RunningHub 两个站点（.ai / .cn）与密钥识别。

实测结论（2026-12-19，本机真机探测）：
- 模型任务接口 `/openapi/v2{path}` 在两站都通，19 个内置模型路径两边一致；
- 大模型接口是分开的两套：`llm.runninghub.ai` 只认 `.ai` 的密钥，
  `llm.runninghub.cn` 只认 `.cn` 的密钥，交叉发送一律 401；
- 主站 `www.runninghub.*` 的 `/chat/completions` 两边都不存在（任意未知路径回 401），
  文本必须走 llm 域名。

识别密钥属于哪一站，用一个「不存在的模型名」打 `/v1/chat/completions`：
鉴权在模型校验之前，所以
    404 → 这把密钥在这一站可用
    401 → 不属于这一站
这样不需要真的生成内容，不扣额度、不计费。
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, Tuple

SITES: Dict[str, Dict[str, str]] = {
    "ai": {
        "label": "runninghub.ai",
        "main": "https://www.runninghub.ai",
        "llm": "https://llm.runninghub.ai/v1",
    },
    "cn": {
        "label": "runninghub.cn",
        "main": "https://www.runninghub.cn",
        "llm": "https://llm.runninghub.cn/v1",
    },
}

AUTO_SITE = "自动（按密钥识别）"
SITE_CHOICES = [AUTO_SITE, "runninghub.ai", "runninghub.cn"]

# 识别顺序：先用 .ai（多数用户），不通再试 .cn
_PROBE_ORDER = ("ai", "cn")

_PROBE_BODY = {
    "model": "__draftbench_probe__/nonexistent",
    "messages": [{"role": "user", "content": "x"}],
    "max_tokens": 1,
    "stream": False,
}
_PROBE_MODEL = _PROBE_BODY["model"]


def site_of_choice(choice: Any) -> str:
    """下拉值 → 站点代码；「自动」或空返回空串。"""
    text = str(choice or "").strip()
    if not text or text == AUTO_SITE:
        return ""
    if text in SITES:
        return text
    for key, info in SITES.items():
        if text == info["label"]:
            return key
    return ""


def site_label(site: str) -> str:
    return SITES.get(site, {}).get("label", site)


def main_base(site: str) -> str:
    return SITES.get(site or "ai", SITES["ai"])["main"]


def llm_base(site: str) -> str:
    return SITES.get(site or "ai", SITES["ai"])["llm"]


# ------------------------------------------------------------------ 识别缓存
def _cache_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".draftbench", "rh_site.json")


def _key_tag(api_key: str) -> str:
    return hashlib.sha1((api_key or "").encode("utf-8")).hexdigest()[:12]


def _read_cache() -> Dict[str, str]:
    try:
        with open(_cache_path(), "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_cache(tag: str, site: str) -> None:
    data = _read_cache()
    if data.get(tag) == site:
        return
    data[tag] = site
    try:
        os.makedirs(os.path.dirname(_cache_path()), exist_ok=True)
        tmp = f"{_cache_path()}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, _cache_path())
    except OSError:
        pass


def _probe(site: str, api_key: str, proxy: str = "", timeout: float = 20.0) -> str:
    """拿不存在的模型打一下：hit（可用）/ miss（不认）/ unknown（说不清）。"""
    import requests

    url = f"{llm_base(site)}/chat/completions"
    proxies = {"http": proxy, "https": proxy} if proxy else None
    try:
        resp = requests.post(
            url,
            json=_PROBE_BODY,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=max(3.0, float(timeout)),
            proxies=proxies,
        )
    except Exception:  # 网络问题不当作「不认这把密钥」
        return "unknown"
    if resp.status_code == 404:
        return "hit"
    if resp.status_code == 401:
        return "miss"
    # 429 / 402 之类：这一站确实答话了，但判断不了归属
    return "unknown"


def detect_site(
    api_key: str, proxy: str = "", timeout: float = 20.0, use_cache: bool = True
) -> Tuple[str, str, str]:
    """识别密钥属于哪一站。

    返回 (站点代码, 说明, 结论)，结论取值：
        hit     → 站点代码有效
        reject  → 两站都明确拒绝这把密钥
        unknown → 网络 / 限流等原因判断不了（站点代码为空，调用方可自行兜底）
    """
    key = (api_key or "").strip()
    if not key:
        return "", "没拿到密钥：先在节点里填，或让「Key名称」指向密钥文件里的一条", "reject"

    tag = _key_tag(key)
    if use_cache:
        cached = _read_cache().get(tag)
        if cached in SITES:
            return cached, f"沿用上次识别结果（{site_label(cached)}）", "hit"

    unknown = []
    for site in _PROBE_ORDER:
        result = _probe(site, key, proxy=proxy, timeout=timeout)
        if result == "hit":
            _write_cache(tag, site)
            return site, f"密钥在 {site_label(site)} 可用，结果已记下", "hit"
        if result == "unknown":
            unknown.append(site_label(site))
    if unknown:
        return "", f"{('、'.join(unknown))} 没有给出明确答复（可能超时或限流），可手动指定站点", "unknown"
    return "", (
        "这把密钥 `runninghub.ai` 和 `runninghub.cn` 都不认：检查是否复制完整、是否已过期，"
        "或在节点上手动指定站点再试"
    ), "reject"
