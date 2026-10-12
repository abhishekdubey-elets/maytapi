"""FastAPI application factory and ASGI entrypoint.

Wires middleware (request-id correlation, CORS, trusted hosts, gzip), exception handlers, Prometheus
metrics, optional Sentry, and the API routers. Import target: ``app.main:app``.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import sentry_sdk
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import ORJSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import __version__
from app.api.internal import router as internal_router
from app.api.v1.router import api_router
from app.api.v1.routes import health
from app.api.whatsapp_cloud import router as whatsapp_cloud_router
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.core.logging import bind_context, clear_context, configure_logging, get_logger
from app.db.session import dispose_engine
from app.infra.redis import close_redis

logger = get_logger("app")

REQUEST_COUNT = Counter("http_requests_total", "Total HTTP requests", ["method", "path", "status"])
REQUEST_LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["method", "path"])


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    logger.info("startup", env=settings.env, version=__version__)
    if settings.sentry_dsn:
        sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.env, traces_sample_rate=0.1)
    yield
    await close_redis()
    await dispose_engine()
    logger.info("shutdown")


def create_app() -> FastAPI:
    app = FastAPI(
        title="OpenMaytapi API",
        version=__version__,
        description="WhatsApp API SaaS platform — control plane.",
        default_response_class=ORJSONResponse,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    # --- Middleware (order matters; last added runs first) ---
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    if settings.trusted_hosts and settings.trusted_hosts != ["*"]:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id", "X-RateLimit-Remaining", "X-RateLimit-Reset"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id
        bind_context(request_id=request_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            clear_context()
        elapsed = time.perf_counter() - start
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Response-Time"] = f"{elapsed * 1000:.1f}ms"
        # Low-cardinality path label: route template if matched, else the raw path.
        route = request.scope.get("route")
        path_label = getattr(route, "path", request.url.path)
        REQUEST_COUNT.labels(request.method, path_label, response.status_code).inc()
        REQUEST_LATENCY.labels(request.method, path_label).observe(elapsed)
        return response

    # --- Security headers ---
    @app.middleware("http")
    async def security_headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-XSS-Protection", "0")
        if settings.is_production:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    register_exception_handlers(app)

    # --- Routes ---
    app.include_router(health.router)  # /health, /health/ready, /version at root
    app.include_router(internal_router)  # /internal/bridge/* (bridge → control plane)
    app.include_router(whatsapp_cloud_router)  # /webhooks/whatsapp (Meta Cloud API → AI employee)
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    if settings.prometheus_enabled:

        @app.get("/metrics", include_in_schema=False)
        async def metrics() -> Response:
            return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/", include_in_schema=False)
    async def root() -> dict:
        return {
            "name": "OpenMaytapi API",
            "version": __version__,
            "docs": "/docs",
            "health": "/health",
        }

    return app


app = create_app()
