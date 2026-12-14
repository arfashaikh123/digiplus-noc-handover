"""Shared response contract for the NOC API."""
from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse

from app.config import settings


def envelope(data: Any = None, *, status: str = "success", message: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "handover_ref": settings.handover_ref,
        "status": status,
        "data": data,
    }
    if message is not None:
        payload["message"] = message
    return payload


def json_response(
    data: Any = None,
    *,
    status: str = "success",
    status_code: int = 200,
    message: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        content=envelope(data, status=status, message=message),
        status_code=status_code,
        headers=headers,
    )
