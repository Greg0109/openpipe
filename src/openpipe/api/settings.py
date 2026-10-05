"""``GET/PATCH /api/settings``."""

from typing import Any

from fastapi import APIRouter

from openpipe.api.deps import Svc
from openpipe.models import SettingsResponse


router = APIRouter(tags=["settings"])


@router.get("/settings")
async def get_settings(svc: Svc) -> SettingsResponse:
    """Return every editable setting with its effective value."""
    return SettingsResponse(fields=svc.settings.fields())


@router.patch("/settings")
async def patch_settings(changes: dict[str, Any], svc: Svc) -> SettingsResponse:
    """Validate and persist overrides (422 invalid, 409 locked by environment)."""
    return SettingsResponse(fields=svc.settings.patch(changes))
