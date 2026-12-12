"""FastAPI entry point."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from app.auth import UserDep
from app.config import Settings, get_settings
from app.db import open_pool
from app.files import router as files_router
from app.observability import (
    RequestContextMiddleware,
    configure_logging,
    error_response,
    init_error_tracking,
    request_id_var,
)
from app.search import router as search_router
from app.uploads import router as uploads_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)
    init_error_tracking(settings, "api")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.pool = open_pool(settings.database_url) if settings.database_url else None
        yield
        if app.state.pool is not None:
            app.state.pool.close()

    app = FastAPI(title="Search Platform API", docs_url=None, redoc_url=None, lifespan=lifespan)

    # Middleware order: the last one added runs first. CORS is outermost so that every
    # response, including errors, carries CORS headers; then security headers; then the
    # request context, which turns crashes into JSON errors with a request ID.
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(BaseHTTPMiddleware, dispatch=security_headers)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.web_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )

    # Every error body has the same shape: {"detail": str, "request_id": str}.
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        response = error_response(exc.status_code, str(exc.detail), request_id_var.get())
        for key, value in (exc.headers or {}).items():
            response.headers[key] = value
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
        return error_response(
            422, f"Invalid {field}: {first.get('msg', 'bad value')}", request_id_var.get()
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        """Liveness: the process is up (no dependencies checked)."""
        return {"status": "ok", "release": settings.release or "dev"}

    @app.get("/health/ready")
    def ready(request: Request):
        """Readiness: the database answers. Load balancers stop routing here on 503."""
        pool = getattr(request.app.state, "pool", None)
        if pool is None:
            return error_response(503, "Database is not configured.", request_id_var.get())
        try:
            with pool.connection(timeout=2) as conn:
                conn.execute("select 1")
        except Exception:
            logging.getLogger("health").warning("database not ready", exc_info=True)
            return error_response(503, "Database is not reachable.", request_id_var.get())
        return {"status": "ready"}

    @app.get("/me")
    def me(user: UserDep) -> dict[str, str | None]:
        return {"id": str(user.id), "email": user.email}

    app.include_router(uploads_router)
    app.include_router(files_router)
    app.include_router(search_router)
    return app
