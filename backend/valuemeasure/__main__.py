"""命令行入口：python backend/run.py --port 6880"""

from __future__ import annotations

import argparse
import sys
import threading
import webbrowser

from . import config
from .server import serve


def _ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # pragma: no cover - 终端不支持时忽略
                pass


def main(argv: list[str] | None = None) -> None:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="valuemeasure",
        description="StellarConvoyage · 利率预期 × 估值水位映射跟踪系统",
    )
    parser.add_argument("--host", default=config.HOST, help="监听地址（默认 0.0.0.0）")
    parser.add_argument("--port", type=int, default=config.PORT, help="监听端口（默认 6880）")
    parser.add_argument("--no-sync", action="store_true", help="启动时不自动同步外部数据源")
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    args = parser.parse_args(argv)

    if args.open:
        browser_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
        url = f"http://{browser_host}:{args.port}"
        threading.Timer(1.4, lambda: webbrowser.open(url)).start()

    serve(host=args.host, port=args.port, auto_sync=not args.no_sync)


if __name__ == "__main__":
    main()
