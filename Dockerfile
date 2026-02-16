# ── Stage 1: Build frontend ──
FROM node:20-alpine AS frontend-build
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci
COPY frontend/ .
RUN npm run build

# ── Stage 2: Python backend ──
FROM python:3.12-slim AS runtime
LABEL maintainer="WindScout"

ENV PYTHONUNBUFFERED=1 \
    WINDSCOUT_DATA_DIR=/app/data \
    WINDSCOUT_OUTPUT_DIR=/app/output

WORKDIR /app

# System deps for lxml/numpy
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libxml2-dev libxslt1-dev && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY backend/ backend/

RUN pip install --no-cache-dir -e .

# Copy built frontend
COPY --from=frontend-build /build/dist frontend/dist

RUN mkdir -p /app/data /app/output

EXPOSE 8000

CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
