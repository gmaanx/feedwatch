import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, health, ops, records, rss_feeds, sources
from app.config import get_settings
from app.db.session import dispose_engine
from app.extraction.browser_pool import close_browser_pool
from app.extraction.http_client import close_http_client
from app.logging_config import configure_logging, correlation_id_ctx, get_logger
from app.scheduler.engine import PersistentScheduler
from app.scripts.seed_admin import seed_admin_user


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    logger = get_logger(__name__)
    logger.info("feedwatch_api_starting", env=settings.app_env)

    try:
        await seed_admin_user()
    except Exception as exc:
        logger.warning("admin_seed_deferred", error=str(exc))

    embedded_scheduler: PersistentScheduler | None = None
    scheduler_task: asyncio.Task[None] | None = None
    if settings.enable_embedded_scheduler:
        embedded_scheduler = PersistentScheduler(worker_id="embedded-api-scheduler")
        scheduler_task = asyncio.create_task(embedded_scheduler.run_forever())

    try:
        yield
    finally:
        if embedded_scheduler is not None:
            embedded_scheduler.request_stop()
        if scheduler_task is not None:
            try:
                await asyncio.wait_for(scheduler_task, timeout=10.0)
            except Exception:
                scheduler_task.cancel()
        await close_browser_pool()
        await close_http_client()
        await dispose_engine()
        logger.info("feedwatch_api_stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="FeedWatch API",
        description="Automated Web Monitoring, Historical Persistence & RSS 2.0 Engine",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-ID"],
        expose_headers=["X-Correlation-ID", "ETag", "Last-Modified"],
    )

    @app.middleware("http")
    async def request_context_and_security_headers(request: Request, call_next: object) -> Response:
        corr_id = request.headers.get("x-correlation-id") or uuid.uuid4().hex[:16]
        token = correlation_id_ctx.set(corr_id)
        started = time.perf_counter()
        try:
            response: Response = await call_next(request)  # type: ignore[operator]
        finally:
            correlation_id_ctx.reset(token)

        duration_ms = int((time.perf_counter() - started) * 1000)
        response.headers["X-Correlation-ID"] = corr_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if not request.url.path.startswith("/healthz"):
            get_logger("http").info(
                "http_request",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=duration_ms,
                correlation_id=corr_id,
            )
        return response

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(sources.router)
    app.include_router(records.router)
    app.include_router(rss_feeds.router)
    app.include_router(ops.router)
    return app


app = create_app()
