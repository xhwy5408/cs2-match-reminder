import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.redis_client import get_redis_status
from app.core.scheduler import get_scheduler_status, start_scheduler, stop_scheduler
from app.database import get_db
from app.routers.auth import router as auth_router
from app.routers.matches import router as matches_router
from app.routers.reminders import router as reminders_router
from app.routers.subscription import router as subscriptions_router
from app.routers.teams import router as teams_router

load_dotenv()

logger = logging.getLogger("cs2_reminder.main")

STATIC_DIR = Path(__file__).resolve().parent / "static"
APP_ROOT_PATH = os.getenv("APP_ROOT_PATH", "").strip().rstrip("/")
DOCS_ENABLED = os.getenv("DOCS_ENABLED", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
MAX_REQUEST_BODY_BYTES = int(os.getenv("MAX_REQUEST_BODY_BYTES", str(1024 * 1024)))
CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' https: http: data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(
    title="CS2 赛事订阅与提醒系统",
    lifespan=lifespan,
    root_path=APP_ROOT_PATH,
    docs_url="/docs" if DOCS_ENABLED else None,
    redoc_url="/redoc" if DOCS_ENABLED else None,
    openapi_url="/openapi.json" if DOCS_ENABLED else None,
)

class RootPathSafeStaticFiles(StaticFiles):
    """兼容 Nginx 剥离前缀（如 /cs2/）与 FastAPI root_path 共存时的静态文件路径解析。"""

    def get_path(self, scope) -> str:
        path = scope.get("path", "")
        if path.startswith("/static/"):
            return super().get_path({**scope, "root_path": "/static"})
        return super().get_path(scope)


app.mount("/static", RootPathSafeStaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    # 限制请求体大小（防超大载荷消耗内存）
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_REQUEST_BODY_BYTES:
                return JSONResponse(status_code=413, content={"detail": "请求体过大"})
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "无效的 Content-Length"})

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    # 保留 Swagger UI 正常运行（DOCS_ENABLED=true 时）
    if not request.url.path.endswith(("/docs", "/redoc", "/docs/oauth2-redirect")):
        response.headers.setdefault("Content-Security-Policy", CSP_POLICY)
    return response

app.include_router(teams_router)
app.include_router(auth_router)
app.include_router(subscriptions_router)
app.include_router(matches_router)
app.include_router(reminders_router)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "cs2-reminder"}


@app.get("/health/db")
def health_check_db(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "connected"}
    except Exception as exc:
        logger.warning("数据库健康检查失败: %s", exc)
        raise HTTPException(status_code=503, detail="数据库连接不可用")


@app.get("/health/scheduler")
def health_check_scheduler():
    return get_scheduler_status()


@app.get("/health/redis")
def health_check_redis():
    return get_redis_status()
