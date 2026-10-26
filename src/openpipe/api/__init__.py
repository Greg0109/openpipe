"""HTTP API routers (all mounted below ``/api``)."""

from fastapi import APIRouter

from openpipe.api import aws_login, debug, detect, events, fs, repositories, runs, settings, setup, stats, system


def build_router() -> APIRouter:
    """Assemble the ``/api`` router."""
    router = APIRouter(prefix="/api")
    for module in (system, setup, settings, aws_login, repositories, runs, events, stats, fs, detect, debug):
        router.include_router(module.router)
    return router
