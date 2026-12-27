"""轻量 Web 框架：路由、JSON 信封、静态资源与 SPA 回退（零依赖）。"""

from __future__ import annotations

import json
import mimetypes
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import config
from .utils.common import now_iso
from .utils.errors import AppError, NotFoundError, ValidationError


class Request:
    def __init__(self, method: str, path: str, query: dict[str, list[str]], body: bytes, headers):
        self.method = method
        self.path = path
        self.query = query
        self.headers = headers
        self.raw_body = body
        self._json: dict | None = None
        self._json_parsed = False

    @property
    def json(self) -> dict:
        if self._json_parsed:
            return self._json or {}
        self._json_parsed = True
        if not self.raw_body:
            self._json = {}
            return self._json
        try:
            parsed = json.loads(self.raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError("请求体不是合法的 JSON") from exc
        if not isinstance(parsed, dict):
            raise ValidationError("请求体必须是 JSON 对象")
        self._json = parsed
        return parsed

    def q(self, key: str, default: str | None = None) -> str | None:
        values = self.query.get(key)
        return values[-1] if values else default

    def q_int(self, key: str, default: int, low: int, high: int) -> int:
        raw = self.q(key)
        if raw is None or raw == "":
            return default
        try:
            value = int(float(raw))
        except ValueError as exc:
            raise ValidationError(f"参数 {key} 必须为整数") from exc
        return max(low, min(high, value))

    def q_list(self, key: str) -> list[str]:
        raw = self.q(key)
        if not raw:
            return []
        return [item.strip() for item in raw.split(",") if item.strip()]


class Response:
    def __init__(
        self,
        body: bytes,
        *,
        status: int = 200,
        content_type: str = "application/json; charset=utf-8",
        headers: dict[str, str] | None = None,
    ):
        self.body = body
        self.status = status
        self.content_type = content_type
        self.headers = headers or {}

    @classmethod
    def json(cls, payload: dict, *, status: int = 200) -> "Response":
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return cls(body, status=status, content_type="application/json; charset=utf-8")

    @classmethod
    def text(cls, content: str, *, content_type: str = "text/plain; charset=utf-8") -> "Response":
        return cls(content.encode("utf-8"), content_type=content_type)


class Router:
    def __init__(self):
        self._routes: dict[tuple[str, str], callable] = {}

    def add(self, method: str, path: str, handler) -> None:
        self._routes[(method.upper(), path)] = handler

    def get(self, path: str, handler) -> None:
        self.add("GET", path, handler)

    def post(self, path: str, handler) -> None:
        self.add("POST", path, handler)

    def dispatch(self, method: str, path: str, request: Request):
        handler = self._routes.get((method.upper(), path))
        if handler is None:
            raise NotFoundError(f"未找到接口 {method} {path}")
        return handler(request)


class Application:
    def __init__(self, router: Router, sync_service):
        self.router = router
        self.sync_service = sync_service


def _envelope(payload) -> dict:
    return {"ok": True, "data": payload, "generatedAt": now_iso()}


def _placeholder_page() -> str:
    return """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>StellarConvoyage · 前端未构建</title>
<style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#17171d;color:#fafdfc;
font-family:"Segoe UI","Microsoft YaHei",sans-serif}
.card{max-width:640px;padding:40px;border:1px solid rgba(186,148,148,0.45);border-radius:18px;
background:linear-gradient(180deg,#24242c,#1e1e25);box-shadow:0 26px 62px -40px rgba(6,6,9,0.95)}
h1{font-size:22px;margin:0 0 8px}p{color:#e4e8e8;line-height:1.7}
code{background:#101015;padding:2px 6px;border-radius:4px;color:#fafdfc}
a{color:#d6b3b3}
</style></head><body><div class="card">
<h1>前端尚未构建</h1>
<p>后端 API 已就绪。请在 <code>frontend/</code> 目录执行 <code>pnpm install &amp;&amp; pnpm build</code>，
或直接运行仓库根目录的 <code>scripts\\start.ps1</code>（会自动完成构建）。</p>
<p>你也可以先访问 <a href="/api/market/snapshot">/api/market/snapshot</a> 检查数据接口。</p>
</div></body></html>"""


# Windows 的 mimetypes 注册表缺少 .webp，站点图标等静态资源需要显式补齐
_EXTRA_CONTENT_TYPES = {".webp": "image/webp"}


def _content_type(path: Path) -> str:
    """推断静态资源的 Content-Type，补齐系统 mimetypes 缺失的类型。"""
    ext = Path(path).suffix.lower()
    if ext in _EXTRA_CONTENT_TYPES:
        return _EXTRA_CONTENT_TYPES[ext]
    content_type, _ = mimetypes.guess_type(str(path))
    if content_type is None:
        content_type = "application/octet-stream"
    if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
        content_type += "; charset=utf-8"
    return content_type


def _docs_response(relative: str) -> Response:
    """提供仓库 docs 目录下的静态资源（复盘截图等），路径限定在 DOCS_DIR 内。"""
    root = config.DOCS_DIR.resolve()
    candidate = (root / relative).resolve()
    if candidate != root and root not in candidate.parents:
        raise NotFoundError("非法资源路径")
    if not candidate.is_file():
        raise NotFoundError("资源不存在")

    data = candidate.read_bytes()
    content_type = _content_type(candidate)
    return Response(
        data,
        content_type=content_type,
        headers={"Cache-Control": "public, max-age=600"},
    )


def _static_response(path: str) -> Response:
    dist = config.FRONTEND_DIST
    index = dist / "index.html"
    if not index.exists():
        return Response.text(_placeholder_page(), content_type="text/html; charset=utf-8")

    root = dist.resolve()
    relative = unquote(path).lstrip("/")
    candidate = (root / relative).resolve()
    if candidate != root and root not in candidate.parents:
        raise NotFoundError("非法资源路径")

    if candidate.is_dir():
        candidate = candidate / "index.html"
    if not candidate.is_file():
        if "." in Path(relative).name:
            raise NotFoundError("资源不存在")
        candidate = index

    data = candidate.read_bytes()
    content_type = _content_type(candidate)
    cache = "no-cache"
    if "/assets/" in str(candidate).replace("\\", "/"):
        cache = "public, max-age=31536000, immutable"
    return Response(
        data,
        content_type=content_type,
        headers={"Cache-Control": cache},
    )


class VmsRequestHandler(BaseHTTPRequestHandler):
    server_version = "StellarConvoyage/1.0"
    application: Application

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003 - 基类接口
        return

    def do_GET(self) -> None:  # noqa: N802
        self._handle("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._handle("POST")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.end_headers()

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return b""
        if length > 2 * 1024 * 1024:
            raise ValidationError("请求体过大")
        return self.rfile.read(length)

    def _handle(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path) or "/"
        try:
            if path.startswith("/api/"):
                request = Request(
                    method,
                    path,
                    parse_qs(parsed.query, keep_blank_values=True),
                    self._read_body(),
                    self.headers,
                )
                result = self.application.router.dispatch(method, path, request)
                response = result if isinstance(result, Response) else Response.json(_envelope(result))
            else:
                if method != "GET":
                    raise NotFoundError("静态资源仅支持 GET")
                if path.startswith("/docs/"):
                    # path 已在上方 unquote 过，这里不再二次解码，避免目录穿越
                    response = _docs_response(path[len("/docs/") :])
                else:
                    response = _static_response(path)
        except AppError as exc:
            response = Response.json(
                {"ok": False, "error": exc.to_dict(), "generatedAt": now_iso()},
                status=exc.status,
            )
        except Exception as exc:  # pragma: no cover - 兜底
            import logging

            logging.getLogger("valuemeasure.web").error(
                "未处理异常 %s %s: %s\n%s", method, path, exc, traceback.format_exc()
            )
            response = Response.json(
                {
                    "ok": False,
                    "error": {"code": "internal_error", "message": "服务器内部错误"},
                    "generatedAt": now_iso(),
                },
                status=500,
            )

        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in response.headers.items():
            self.send_header(key, value)
        self.end_headers()
        if method != "HEAD":
            try:
                self.wfile.write(response.body)
            except (BrokenPipeError, ConnectionResetError):
                pass


def create_server(application: Application, host: str, port: int) -> ThreadingHTTPServer:
    handler_class = type(
        "BoundVmsHandler",
        (VmsRequestHandler,),
        {"application": application},
    )
    server = ThreadingHTTPServer((host, port), handler_class)
    server.daemon_threads = True
    return server
