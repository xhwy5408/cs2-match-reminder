import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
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

STATIC_DIR = Path(__file__).resolve().parent / "static"
APP_ROOT_PATH = os.getenv("APP_ROOT_PATH", "").strip().rstrip("/")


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
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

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
        raise HTTPException(status_code=503, detail=f"数据库连接失败: {exc}")


@app.get("/health/scheduler")
def health_check_scheduler():
    return get_scheduler_status()


@app.get("/health/redis")
def health_check_redis():
    return get_redis_status()
