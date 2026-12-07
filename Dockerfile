# Stage 1: Build React + TypeScript frontend bundle
FROM node:22-alpine AS frontend-builder
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Production Python 3.12 runtime serving API + built SPA
FROM python:3.12-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.6.14 /uv /usr/local/bin/uv

WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/app ./app
COPY --from=frontend-builder /build/frontend/dist /app/static

ENV STATIC_DIR=/app/static
ENV DEV_MODE=false
ENV ENABLE_DEMO_MODE=true
ENV DATABASE_URL=sqlite:////tmp/medpulse.db

EXPOSE 8000
CMD ["sh", "-c", "uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
