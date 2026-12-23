"""抓取层：带超时、大小上限、压缩与编码处理的 HTTP 请求。"""

from __future__ import annotations

import gzip
import re
import urllib.error
import urllib.request
import zlib

DEFAULT_TIMEOUT = 30
MAX_BYTES = 3 * 1024 * 1024
USER_AGENT = "Watchtower/1.0 (+https://github.com/yehuoshun/watchtower)"


class FetchError(Exception):
    """网络抓取失败。"""


def fetch(
    url: str,
    headers: dict[str, str] | None = None,
    *,
    timeout: int = DEFAULT_TIMEOUT,
    max_bytes: int = MAX_BYTES,
    data: bytes | None = None,
) -> tuple[bytes, dict[str, str]]:
    """请求一个 URL（默认 GET；传 data 时为 POST），返回 (响应体字节, 小写 key 的响应头)。"""
    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate",
    }
    if headers:
        req_headers.update(headers)
    method = "POST" if data is not None else "GET"
    request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            raw = resp.read(max_bytes + 1)
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            if len(raw) > max_bytes:
                raise FetchError(f"响应超过上限 {max_bytes} 字节")
            encoding = resp_headers.get("content-encoding", "").lower()
            if encoding == "gzip":
                raw = gzip.decompress(raw)
            elif encoding == "deflate":
                try:
                    raw = zlib.decompress(raw)
                except zlib.error:
                    raw = zlib.decompress(raw, -zlib.MAX_WBITS)
            return raw, resp_headers
    except FetchError:
        raise
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(300).decode("utf-8", "replace").strip().replace("\n", " ")
        except Exception:
            pass
        raise FetchError(
            f"HTTP {exc.code} {exc.reason}" + (f": {detail[:160]}" if detail else "")
        ) from exc
    except urllib.error.URLError as exc:
        raise FetchError(f"请求失败: {exc.reason}") from exc
    except Exception as exc:  # 超时、连接中断等
        raise FetchError(f"{type(exc).__name__}: {exc}") from exc


def decode_body(raw: bytes, headers: dict[str, str]) -> str:
    """按响应头里的 charset 解码，缺省 utf-8。"""
    content_type = headers.get("content-type", "")
    charset = "utf-8"
    match = re.search(r"charset=([\w\-]+)", content_type, re.I)
    if match:
        charset = match.group(1)
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")
