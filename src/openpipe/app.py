"""Main web service entry point."""

import asyncio
import contextlib
import logging
import secrets
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Scope

from openpipe.api import build_router
from openpipe.config.config import (
    initialize_logging,
    settings,
)
from openpipe.docker_engine import missing_tools
from openpipe.errors import OpenPipeError
from openpipe.mcp_server import BearerAuth, build_mcp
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


def mcp_transport_security() -> TransportSecuritySettings:
    """
    Host/Origin allow-list of ``/mcp`` (DNS-rebinding protection): localhost plus ``security.allowed_hosts``.

    List the hostnames the service is reached under (e.g. ``openpipe.lan``); each is accepted with or without a port.
    """
    hosts = ["localhost", "127.0.0.1", "[::1]", *[str(h) for h in settings.get("security.allowed_hosts", []) or []]]
    entries = [entry for host in hosts for entry in (host, f"{host}:*")]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=entries,
        allowed_origins=[f"{scheme}://{entry}" for entry in entries for scheme in ("http", "https")],
    )


def build_mcp_app(application: FastAPI) -> tuple[httpx.AsyncClient, Starlette]:
    """
    Create the MCP endpoint of ``application`` and the client its tools use.

    The tools call the API of this very app in-process (ASGI), so the HTTP API stays the single implementation.
    """

    def api_token() -> str:
        svc: Services | None = getattr(application.state, "services", None)
        return svc.settings.get_str("security.api_token") if svc else ""

    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application),
        base_url="http://openpipe.internal",
        auth=BearerAuth(api_token),
        timeout=3600.0,
    )
    mcp_app = build_mcp(client).streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=mcp_transport_security(),
    )
    return client, mcp_app


def is_protected(path: str) -> bool:
    """Whether ``path`` belongs to the API or the MCP endpoint (the UI assets and ``/alive`` stay public)."""
    return path == "/api" or path.startswith(("/api/", "/mcp"))


def token_matches(request: Request, token: str) -> bool:
    """
    Check the request's credentials against ``token`` in constant time.

    Accepts ``Authorization: Bearer``, ``X-OpenPipe-Token``, and ``?token=`` on event streams only (the browser
    ``EventSource`` cannot set headers).
    """
    candidates = [request.headers.get("x-openpipe-token", "")]
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer":
        candidates.append(value.strip())
    if request.url.path.endswith("/events"):
        candidates.append(request.query_params.get("token", ""))
    return any(secrets.compare_digest(candidate.encode(), token.encode()) for candidate in candidates if candidate)


LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip")


def is_local(request: Request) -> bool:
    """
    Whether ``request`` comes from this machine, addressed as localhost.

    The peer must be loopback, the ``Host`` header must name loopback and no proxy header may be present: a tailnet
    or reverse proxy forwarding to ``127.0.0.1`` also shows up as a loopback peer, but with its own ``Host``.
    """
    peer = request.client.host if request.client else ""
    host = request.headers.get("host", "").rpartition(":")[0] if ":" in request.headers.get("host", "") else ""
    host = (host or request.headers.get("host", "")).strip("[]")
    return peer in LOOPBACK_HOSTS and host in LOOPBACK_HOSTS and not any(h in request.headers for h in PROXY_HEADERS)


def unauthorized(request: Request) -> Response | None:
    """Return the 401 response when ``security.api_token`` is set and the request lacks it, else ``None``."""
    svc: Services | None = getattr(request.app.state, "services", None)
    token = svc.settings.get_str("security.api_token") if svc else ""
    if not token or not is_protected(request.url.path) or token_matches(request, token):
        return None
    if svc.settings.get_bool("security.token_remote_only") and is_local(request):
        return None
    return JSONResponse(
        {"detail": "missing or invalid API token"},
        status_code=status.HTTP_401_UNAUTHORIZED,
        headers={"WWW-Authenticate": "Bearer"},
    )


def create_app(services: Services | None = None, enable_watcher: bool = True) -> FastAPI:  # noqa: C901
    """
    Build the FastAPI application.

    Args:
        services: pre-built service container (tests); by default created from the Dynaconf settings at startup.
        enable_watcher: run the background watcher (disabled in tests).
    """

    @asynccontextmanager
    async def lifespan(instance: FastAPI) -> AsyncGenerator[None]:
        """Manage app lifecycle: build services, start the run manager, the MCP session manager and the watcher."""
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
        if missing := missing_tools():
            logger.error(
                "required_tools_missing",
                extra={"tools": missing, "hint": "start OpenPipe from `nix develop` (just serve does) or install them"},
            )
        logger.info("application_startup_completed", extra={"app_name": settings.service.app_name})
        async with mcp_app.router.lifespan_context(mcp_app), mcp_client:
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
    mcp_client, mcp_app = build_mcp_app(application)

    @application.middleware("http")
    async def process_request(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Require the bearer token (``security.api_token``) on ``/api`` and ``/mcp`` when one is configured."""
        if denied := unauthorized(request):
            return denied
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
    application.router.routes.extend(mcp_app.routes)  # POST /mcp (streamable HTTP, same auth as /api)

    # Mounted last so API routes always win over static files.
    if FRONTEND_DIR.is_dir():
        application.mount("/", SPAStaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
        logger.info("frontend_mounted", extra={"directory": str(FRONTEND_DIR)})
    return application


initialize_logging()
app = create_app()
