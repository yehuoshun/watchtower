"""读取并校验 targets.json（只支持 HTML 页面监控）。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlparse

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class ConfigError(Exception):
    """targets.json 配置错误。"""


def load_targets(path: Path) -> list[dict]:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"找不到目标配置文件: {path}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} 不是合法 JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("targets"), list):
        raise ConfigError('targets.json 必须是 {"targets": [...]} 结构')

    seen: set[str] = set()
    result: list[dict] = []
    for index, spec in enumerate(data["targets"]):
        where = f"targets[{index}]"
        if not isinstance(spec, dict):
            raise ConfigError(f"{where} 必须是对象")
        spec = dict(spec)
        tid = spec.get("id")
        if not isinstance(tid, str) or not _ID_RE.match(tid):
            raise ConfigError(f"{where}.id 必填，只能是字母/数字/下划线/连字符（最长 64）")
        if tid in seen:
            raise ConfigError(f"{where}.id 重复: {tid}")
        seen.add(tid)
        if spec.get("type") not in (None, "html"):
            raise ConfigError(f"{where}.type 只支持 html")
        spec["type"] = "html"
        if not isinstance(spec.get("name"), str) or not spec["name"].strip():
            spec["name"] = tid
        if "enabled" in spec and not isinstance(spec["enabled"], bool):
            raise ConfigError(f"{where}.enabled 必须是 true/false")
        spec.setdefault("enabled", True)
        url = spec.get("url")
        parsed = urlparse(url) if isinstance(url, str) else None
        if parsed is None or parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ConfigError(f"{where}.url 必填，必须是 http(s) 地址")
        selector = spec.get("selector")
        if selector is not None and not isinstance(selector, str):
            raise ConfigError(f"{where}.selector 必须是字符串")
        headers = spec.get("headers")
        if headers is not None and (
            not isinstance(headers, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items())
        ):
            raise ConfigError(f"{where}.headers 必须是字符串键值对象")
        ignore = spec.get("ignore_patterns")
        if ignore is not None:
            if not isinstance(ignore, list) or not all(isinstance(p, str) for p in ignore):
                raise ConfigError(f"{where}.ignore_patterns 必须是字符串数组")
            for pattern in ignore:
                try:
                    re.compile(pattern)
                except re.error as exc:
                    raise ConfigError(
                        f"{where}.ignore_patterns 含无效正则 {pattern!r}: {exc}"
                    ) from exc
        result.append(spec)
    return result
