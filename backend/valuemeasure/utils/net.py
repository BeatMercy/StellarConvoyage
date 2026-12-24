"""极简 HTTP 抓取工具（仅标准库）。

数据源大多返回 text/csv 或 JSON，使用 identity 编码以避免手工解压；
对超时 / 连接错误统一抛出 HttpFetchError，由数据层决定降级策略。
"""

from __future__ import annotations

import socket
import urllib.error
import urllib.request

from ..config import USER_AGENT


class HttpFetchError(RuntimeError):
    def __init__(self, url: str, reason: str, *, status: int | None = None):
        super().__init__(f"{url} -> {reason}")
        self.url = url
        self.reason = reason
        self.status = status


def fetch_text(
    url: str,
    *,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
    body: str | bytes | None = None,
) -> str:
    """GET 一段文本；传入 body 时改为 POST（body 为 str 时按 UTF-8 编码）。"""
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/csv,application/json,text/plain,*/*",
        "Accept-Encoding": "identity",
        "Connection": "close",
    }
    if headers:
        request_headers.update(headers)
    payload = body.encode("utf-8") if isinstance(body, str) else body
    request = urllib.request.Request(
        url,
        data=payload,
        headers=request_headers,
        method="POST" if payload is not None else None,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            charset = response.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, errors="replace")
    except urllib.error.HTTPError as exc:
        raise HttpFetchError(url, f"HTTP {exc.code}", status=exc.code) from exc
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
        reason = getattr(exc, "reason", exc)
        raise HttpFetchError(url, str(reason)) from exc
    except OSError as exc:  # pragma: no cover - 平台相关网络错误
        raise HttpFetchError(url, str(exc)) from exc


def fetch_bytes(url: str, *, timeout: float = 20.0, headers: dict[str, str] | None = None) -> bytes:
    """抓取原始字节，供 GBK 等非 UTF-8 数据源自行解码。"""
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        "Accept-Encoding": "identity",
        "Connection": "close",
    }
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise HttpFetchError(url, f"HTTP {exc.code}", status=exc.code) from exc
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
        reason = getattr(exc, "reason", exc)
        raise HttpFetchError(url, str(reason)) from exc
    except OSError as exc:  # pragma: no cover
        raise HttpFetchError(url, str(exc)) from exc
