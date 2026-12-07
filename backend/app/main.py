"""FastAPI application entrypoint for MedPulse AI."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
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
        allow_origins=settings.cors_origins,
        allow_origin_regex=settings.cors_origin_regex,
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

    dist_dir = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    assets_dir = dist_dir / "assets"
    if dist_dir.is_dir() and assets_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @application.get("/{full_path:path}", include_in_schema=False)
        async def _serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(dist_dir.resolve()):
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")

    return application


app = create_app()
