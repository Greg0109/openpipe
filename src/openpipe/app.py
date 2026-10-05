"""Main web service entry point."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Scope

from openpipe.api import build_router
from openpipe.config.config import (
    initialize_logging,
    settings,
)
from openpipe.errors import OpenPipeError
from openpipe.services import Services, build_services


logger = logging.getLogger(__name__)

# Built frontend (Vite `dist/`). Set by the Docker image / Nix package; unset in plain dev (Vite serves it).
FRONTEND_DIR = Path(settings.get("service.frontend_dir", "") or "")


class SPAStaticFiles(StaticFiles):
    """Static files that fall back to ``index.html`` for client-side routes (deep links, page reloads)."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        """Serve the file, or ``index.html`` for unknown extensionless non-API paths."""
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            # Missing assets and API paths stay real 404s; anything else is a React Router route.
            is_api = path.split("/", maxsplit=1)[0] == "api"
            if exc.status_code != status.HTTP_404_NOT_FOUND or Path(path).suffix or is_api:
                raise
            return await super().get_response("index.html", scope)


def create_app(services: Services | None = None, enable_watcher: bool = True) -> FastAPI:
    """
    Build the FastAPI application.

    Args:
        services: pre-built service container (tests); by default created from the Dynaconf settings at startup.
        enable_watcher: run the background watcher (disabled in tests).
    """

    @asynccontextmanager
    async def lifespan(instance: FastAPI) -> AsyncGenerator[None]:
        """Manage app lifecycle: build services, start the run manager and the watcher."""
        svc = services or build_services(settings, env_name=str(settings.current_env))
        instance.state.services = svc
        await svc.sources.prune_worktrees()
        await svc.run_manager.start()
        watcher_task = None
        if enable_watcher:
            watcher_task = asyncio.create_task(
                svc.watcher.run_forever(
                    lambda: svc.settings.get_bool("watcher.enabled"),
                    lambda: svc.settings.get_int("watcher.interval_seconds"),
                ),
                name="watcher",
            )
        logger.info("application_startup_completed", extra={"app_name": settings.service.app_name})
        yield
        if watcher_task:
            watcher_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher_task
        await svc.run_manager.stop()
        if services is None:
            svc.close()
        logger.info("application_shutdown_completed")

    application = FastAPI(title="OpenPipe", lifespan=lifespan)

    @application.middleware("http")
    async def process_request(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Middleware hook (request/response processing)."""
        return await call_next(request)

    @application.exception_handler(OpenPipeError)
    async def handle_domain_error(_request: Request, error: OpenPipeError) -> JSONResponse:
        """Map domain errors to ``{"detail": str}`` with their status code."""
        return JSONResponse({"detail": error.detail}, status_code=error.status_code)

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, error: RequestValidationError) -> JSONResponse:
        """Report validation problems as a single ``detail`` string (422)."""
        detail = "; ".join(f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in error.errors())
        return JSONResponse({"detail": detail or "invalid request"}, status_code=status.HTTP_422_UNPROCESSABLE_ENTITY)

    @application.get("/alive", status_code=status.HTTP_204_NO_CONTENT)
    async def alive() -> None:
        """Check if service is alive."""
        return

    application.include_router(build_router())

    # Mounted last so API routes always win over static files.
    if FRONTEND_DIR.is_dir():
        application.mount("/", SPAStaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
        logger.info("frontend_mounted", extra={"directory": str(FRONTEND_DIR)})
    return application


initialize_logging()
app = create_app()
