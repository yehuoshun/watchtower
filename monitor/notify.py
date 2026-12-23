"""钉钉自定义机器人通知：支持自定义关键词（固定用“监控更新”）与加签。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.parse

from .fetch import fetch

KEYWORD = "监控更新"


def signed_url(webhook: str, secret: str, timestamp_ms: int | None = None) -> str:
    """按钉钉加签规则给 webhook 追加 timestamp 与 sign。"""
    timestamp = str(timestamp_ms if timestamp_ms is not None else int(time.time() * 1000))
    string_to_sign = f"{timestamp}\n{secret}"
    digest = hmac.new(
        secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256
    ).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(digest).decode("utf-8"))
    sep = "&" if "?" in webhook else "?"
    return f"{webhook}{sep}timestamp={timestamp}&sign={sign}"


def build_payload(update: dict) -> dict:
    """组装钉钉 markdown 消息。标题与正文都保证含关键词，满足“自定义关键词”安全设置。"""
    name = update.get("name") or update.get("id") or "目标"
    title = update.get("title") or f"【{KEYWORD}】{name} 有变化"
    if KEYWORD not in title:
        title = f"【{KEYWORD}】{title}"
    text = update.get("body") or f"### {title}"
    if KEYWORD not in text:
        text = f"### {title}\n\n{text}"
    return {
        "msgtype": "markdown",
        "markdown": {
            "title": title[:100],
            "text": text[:18000],
        },
    }


def send_update(update: dict, env: dict | None = None, fetcher=None) -> None:
    """发送一条更新到钉钉，失败抛异常（由调用方决定是否回写状态）。"""
    env = env if env is not None else os.environ
    webhook = str(env.get("DINGTALK_WEBHOOK") or "").strip()
    if not webhook:
        raise RuntimeError("未配置 DINGTALK_WEBHOOK")
    secret = str(env.get("DINGTALK_SECRET") or "").strip()
    url = signed_url(webhook, secret) if secret else webhook
    payload = build_payload(update)
    fetcher = fetcher or fetch
    raw, _ = fetcher(
        url,
        {"Content-Type": "application/json; charset=utf-8"},
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    )
    try:
        result = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        result = {}
    if not isinstance(result, dict) or int(result.get("errcode", 0)) != 0:
        message = result.get("errmsg") if isinstance(result, dict) else raw[:200]
        raise RuntimeError(f"钉钉返回错误: {message}")


def configured(env: dict | None = None) -> bool:
    env = env if env is not None else os.environ
    return bool(str(env.get("DINGTALK_WEBHOOK") or "").strip())
