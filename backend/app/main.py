"""FastAPI application entrypoint for MedPulse AI."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.routes import router as v1_router
from app.core.config import get_settings
from app.core.middleware import SecurityAndRateLimitMiddleware, register_exception_handlers
from app.db.database import Base, SessionLocal, engine
from app.db.seed import ensure_seeded


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Ensure startup secret validation, DB tables, and initial benchmark seed."""
    get_settings()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        ensure_seeded(db)
    yield


def _mount_frontend_spa(application: FastAPI, static_dir_str: str) -> None:
    """Serve built React SPA assets on the same origin when STATIC_DIR is present."""
    if not static_dir_str:
        return
    static_root = Path(static_dir_str).resolve()
    index_file = static_root / "index.html"
    if not index_file.is_file():
        return

    assets_dir = static_root / "assets"
    if assets_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @application.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
        candidate = (static_root / full_path).resolve()
        if full_path and candidate.is_relative_to(static_root) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index_file)


def create_app() -> FastAPI:
    """Build and configure hardened FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title="MedPulse AI",
        version="1.0.0",
        description="Intelligent healthcare medicine supply forecasting and MILP redistribution API",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.effective_cors_origins(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )
    application.add_middleware(
        SecurityAndRateLimitMiddleware,
        rate_limit_per_minute=settings.rate_limit_per_minute,
    )
    register_exception_handlers(application)
    application.include_router(v1_router)
    _mount_frontend_spa(application, settings.static_dir)
    return application


app = create_app()
