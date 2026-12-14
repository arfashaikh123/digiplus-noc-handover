"""Handover-ref response middleware and exception handlers."""
from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings
from app.core.responses import envelope


class HandoverRefMiddleware(BaseHTTPMiddleware):
    """Ensure every JSON document has a top-level handover_ref.

    Applying this at the middleware layer means individual routes (including
    FastAPI's own validation, 404 and OpenAPI responses) cannot omit it.
    """

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        content_type = response.headers.get("content-type", "")
        if not content_type.startswith("application/json"):
            return response
        if response.status_code == 204:
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])
        try:
            payload: Any = json.loads(body) if body else {}
        except json.JSONDecodeError:
            payload = {"status": "success", "data": body.decode("utf-8", "replace")}
        if isinstance(payload, dict):
            if "handover_ref" not in payload:
                payload = {"handover_ref": settings.handover_ref, **payload}
        else:
            payload = {"handover_ref": settings.handover_ref, "status": "success", "data": payload}
        headers = {
            key: value
            for key, value in response.headers.items()
            if key.lower() not in {"content-length", "content-type"}
        }
        return JSONResponse(
            content=payload,
            status_code=response.status_code,
            headers=headers,
            media_type="application/json",
        )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else json.dumps(exc.detail)
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "handover_ref": settings.handover_ref,
                "status": "error",
                "message": detail,
                "data": None,
                "path": request.url.path,
            },
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "handover_ref": settings.handover_ref,
                "status": "error",
                "message": "Request validation failed",
                "data": {"errors": exc.errors()},
                "path": request.url.path,
            },
        )

    @app.exception_handler(ValidationError)
    async def pydantic_validation_handler(request: Request, exc: ValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "handover_ref": settings.handover_ref,
                "status": "error",
                "message": "Payload validation failed",
                "data": {"errors": json.loads(exc.json())},
                "path": request.url.path,
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        return JSONResponse(
            status_code=500,
            content={
                "handover_ref": settings.handover_ref,
                "status": "error",
                "message": f"{type(exc).__name__}: {exc}",
                "data": None,
                "path": request.url.path,
            },
        )
