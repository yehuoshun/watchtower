"""网页内容检查：抓取页面 → 提取正文 → 归一化 → 指纹 / 差异。"""

from __future__ import annotations

import difflib
import hashlib
import os
import re
from dataclasses import dataclass

from .fetch import FetchError, decode_body, fetch

MAX_SNAPSHOT = 12000
MAX_PREVIEW = 300
MAX_DIFF_LINES = 80
MAX_DIFF_CHARS = 2000
_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class CheckError(Exception):
    """检查失败（选择器无匹配、内容为空、缺少依赖等）。"""


@dataclass
class CheckOutcome:
    fingerprint: str
    snapshot: str
    preview: str
    changed: bool
    baseline: bool
    notify_title: str = ""
    notify_body: str = ""


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def normalize_text(text: str, ignore_patterns: list[str] | None = None) -> str:
    """删掉不稳定片段，逐行去掉首尾空白并压缩行内空白，丢弃空行。"""
    if ignore_patterns:
        for pattern in ignore_patterns:
            try:
                text = re.sub(pattern, "", text)
            except re.error as exc:
                raise CheckError(f"ignore_patterns 正则无效: {pattern!r} ({exc})") from exc
    lines: list[str] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = re.sub(r"[ \t\u00a0]+", " ", raw_line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def unified_diff_text(old: str, new: str) -> str:
    lines = list(
        difflib.unified_diff(
            old.splitlines(),
            new.splitlines(),
            fromfile="上次",
            tofile="本次",
            lineterm="",
            n=1,
        )
    )
    if not lines:
        return "（内容有变化，但截取的快照中看不出具体差异）"
    total = len(lines)
    text = "\n".join(lines[:MAX_DIFF_LINES])
    if total > MAX_DIFF_LINES:
        text += f"\n… 另有 {total - MAX_DIFF_LINES} 行差异未显示"
    return truncate(text, MAX_DIFF_CHARS)


def _resolve_headers(headers: dict[str, str] | None) -> dict[str, str] | None:
    if not headers:
        return None
    resolved: dict[str, str] = {}
    for name, value in headers.items():
        missing: list[str] = []

        def repl(match: re.Match[str]) -> str:
            var = match.group(1)
            val = os.environ.get(var)
            if val is None:
                missing.append(var)
                return ""
            return val

        resolved[name] = _ENV_REF.sub(repl, value)
        if missing:
            raise CheckError(
                f"请求头 {name} 引用的环境变量未设置: {', '.join(sorted(set(missing)))}"
            )
    return resolved


def check_target(spec: dict, prev: dict | None, fetcher=None) -> CheckOutcome:
    """检查一个 HTML 目标。prev 为 None 表示首次（建立基线，不发通知）。"""
    fetcher = fetcher or fetch
    url = spec["url"]
    name = spec.get("name") or spec.get("id") or "目标"
    try:
        raw, headers = fetcher(url, _resolve_headers(spec.get("headers")))
    except FetchError as exc:
        raise CheckError(str(exc)) from exc
    html = decode_body(raw, headers)
    try:
        from bs4 import BeautifulSoup
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确提示
        raise CheckError("缺少依赖 beautifulsoup4，请先运行 pip install -r requirements.txt") from exc
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    selector = spec.get("selector")
    if selector:
        node = soup.select_one(selector)
        if node is None:
            raise CheckError(f"CSS 选择器没有匹配到内容: {selector}")
    else:
        node = soup.body or soup
    text = normalize_text(node.get_text("\n"), spec.get("ignore_patterns"))
    if not text:
        raise CheckError("提取到的页面内容为空")

    fingerprint = sha256_text(text)
    snapshot = text[:MAX_SNAPSHOT]
    baseline = prev is None
    changed = (not baseline) and fingerprint != prev.get("fingerprint")
    title = ""
    body = ""
    if changed:
        diff = unified_diff_text(str(prev.get("snapshot", "")), snapshot)
        title = f"【监控更新】{name} 有变化"
        body = (
            f"### 【监控更新】{name} 有变化\n\n"
            f"页面：{url}\n\n"
            f"````diff\n{diff}\n````"
        )
    return CheckOutcome(
        fingerprint=fingerprint,
        snapshot=snapshot,
        preview=truncate(text, MAX_PREVIEW),
        changed=changed,
        baseline=baseline,
        notify_title=title,
        notify_body=body,
    )
