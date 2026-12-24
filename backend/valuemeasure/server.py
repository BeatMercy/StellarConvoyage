"""HTTP 服务装配与启动。"""

from __future__ import annotations

import logging
import time

from . import config
from .api.routes import AppContext, create_router
from .data.status import data_mode
from .data.sync import SyncService
from .db import db
from .services import track
from .utils.common import now_iso
from .web import Application, create_server

logger = logging.getLogger("valuemeasure.server")


def build_application() -> Application:
    db.init()
    track.seed(db)
    sync = SyncService(db)
    sync.bootstrap()
    router = create_router(
        AppContext(
            db=db,
            sync=sync,
            started_at=time.monotonic(),
            started_iso=now_iso(),
        )
    )
    return Application(router, sync)


def _banner(host: str, port: int) -> str:
    mode = data_mode(db)
    mode_label = config.DATA_MODE_LABELS.get(mode, mode)
    origin = f"http://{host}:{port}"
    frontend = "已构建" if (config.FRONTEND_DIST / "index.html").exists() else "未构建（需 pnpm build）"
    lines = [
        "",
        "  ┌──────────────────────────────────────────────────────────────┐",
        "  │  StellarConvoyage · 利率预期 × 估值水位映射跟踪系统            │",
        "  └──────────────────────────────────────────────────────────────┘",
        f"  Web 界面   {origin}",
        f"  API 入口   {origin}/api/market/snapshot",
        f"  数据模式   {mode_label}   自动同步 {'开启' if config.AUTO_SYNC else '关闭'}",
        f"  前端资源   {frontend}",
        f"  数据库     {config.DB_PATH}",
        "  停止服务   Ctrl + C",
        "",
    ]
    return "\n".join(lines)


def serve(host: str | None = None, port: int | None = None, auto_sync: bool | None = None) -> None:
    if host:
        config.HOST = host
    if port:
        config.PORT = port
    if auto_sync is not None:
        config.AUTO_SYNC = auto_sync

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-7s %(name)s · %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("valuemeasure.web").setLevel(logging.WARNING)

    application = build_application()
    application.sync_service.start_auto_sync()

    try:
        server = create_server(application, config.HOST, config.PORT)
    except OSError as exc:
        logger.error("无法在 %s:%s 启动服务：%s", config.HOST, config.PORT, exc)
        print(f"\n[启动失败] 端口 {config.PORT} 可能已被占用，可使用 --port 指定其他端口。\n")
        raise SystemExit(2) from exc

    print(_banner(config.HOST, config.PORT))
    try:
        server.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        print("\n  正在停止 StellarConvoyage …")
    finally:
        server.server_close()
        logger.info("服务已停止")
