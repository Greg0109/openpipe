"""Main web service entry point."""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from openpipe.config.config import (
    initialize_logging,
    settings,
)


logger = logging.getLogger(__name__)

# Built frontend (Vite `dist/`). Set by the Docker image / Nix package; unset in plain dev (Vite serves it).
FRONTEND_DIR = Path(settings.get("service.frontend_dir", "") or "")


@asynccontextmanager
async def lifespan(instance: FastAPI) -> AsyncGenerator[None, None]:
    """Manage app lifecycle."""
    instance.settings = settings
    logger.info("application_startup_completed", extra={"app_name": settings.service.app_name})
    yield
    logger.info("application_shutdown_completed")


initialize_logging()
app = FastAPI(lifespan=lifespan)
api = APIRouter(prefix="/api")


@app.middleware("http")
async def process_request(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Middleware to perform actions before and after handling the request."""
    # Perform any necessary actions before processing the request
    # Example actions: modifying headers, checking authentication, etc.
    # ....

    response = await call_next(request)

    # Perform any necessary actions after processing the request
    # Example actions: modifying the response, adding cookies, etc.
    # ....
    return response  # noqa: RET504


def say(message: str = "Hello World!") -> str:
    """Say a message."""
    return message


@api.get("/dummy/{item_id}")
async def read_item(item_id: int) -> JSONResponse:
    """Read item."""
    content = {"item_id": item_id, "message": say()}
    return JSONResponse(content=content, status_code=status.HTTP_200_OK)


@app.get("/alive", status_code=status.HTTP_204_NO_CONTENT)
async def alive() -> None:
    """Check if service is alive."""
    return


app.include_router(api)

# Mounted last so API routes always win over static files.
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
    logger.info("frontend_mounted", extra={"directory": str(FRONTEND_DIR)})
