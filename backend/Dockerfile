# syntax=docker/dockerfile:1.7
# Multi-stage build for the OpenMaytapi backend.
#   target=dev  -> hot-reload dev image (used by docker-compose)
#   target=prod -> slim, non-root production image

FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

# --- dependency layer (cached) ---
FROM base AS deps
COPY pyproject.toml ./
RUN pip install --upgrade pip setuptools wheel && \
    pip install "."  # installs runtime deps from pyproject

# --- dev image ---
FROM deps AS dev
RUN pip install ".[dev]" || true
COPY . .
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

# --- prod image ---
FROM base AS prod
# copy site-packages from deps to avoid rebuilding
COPY --from=deps /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=deps /usr/local/bin /usr/local/bin
COPY . .
# non-root
RUN useradd -r -u 10001 appuser && chown -R appuser /app
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD curl -fsS http://localhost:8000/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4", "--proxy-headers"]
