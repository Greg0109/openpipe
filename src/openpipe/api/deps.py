"""FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends, Request

from openpipe.services import Services


def get_services(request: Request) -> Services:
    """Return the service container of the running app."""
    return request.app.state.services


Svc = Annotated[Services, Depends(get_services)]
