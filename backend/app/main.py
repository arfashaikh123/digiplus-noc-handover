"""FastAPI application for the DigiPlus NOC dashboard.

The API loads the compact compressed state written by the pipeline. If no
state exists and ``api.auto_run_if_missing`` is true, it processes the
configured CSV feed once at startup so a fresh checkout works immediately.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.middleware import HandoverRefMiddleware, install_error_handlers
from app.api.routes import router
from app.config import PROJECT_ROOT, settings
from app.services.pipeline_service import manager, run_pipeline
from app.store import clear_store, get_store, load_store_into_memory, utc_now

log = logging.getLogger("digiplus.api")


def _should_auto_run() -> bool:
    return bool(settings.raw.get("api", {}).get("auto_run_if_missing", True))


@asynccontextmanager
async def lifespan(app: FastAPI):
    if load_store_into_memory(settings.state_path) is None:
        if _should_auto_run():
            kpi, cells, maintenance = (
                settings.kpi_path,
                settings.cells_path,
                settings.maintenance_path,
            )
            if all(path.exists() for path in (kpi, cells, maintenance)):
                log.warning("No state file; processing %s once at startup", kpi)
                run_pipeline(
                    settings=settings,
                    kpi_path=kpi,
                    cells_path=cells,
                    maintenance_path=maintenance,
                )
            else:
                log.warning("No state file and source CSVs are missing; upload a feed")
    yield
    clear_store()


app = FastAPI(
    title="DigiPlus NOC Handover API",
    version="2.0.0",
    description=(
        "Network Operations Centre handover analytics for the DigiPlus 48-hour "
        "5-minute KPI feed. Handover reference NOC-5900."
    ),
    lifespan=lifespan,
)

app.add_middleware(HandoverRefMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)
install_error_handlers(app)
app.include_router(router)


@app.get("/", include_in_schema=False)
def root():
    index = PROJECT_ROOT / "frontend" / "dist" / "index.html"
    if index.exists():
        return RedirectResponse(url="/dashboard/")
    return JSONResponse(
        {
            "handover_ref": settings.handover_ref,
            "service": "DigiPlus NOC Handover API",
            "docs": "/docs",
            "health": "/api/health",
            "summary": "/api/summary",
        }
    )


dist = PROJECT_ROOT / "frontend" / "dist"
if dist.exists():
    app.mount("/dashboard", StaticFiles(directory=str(dist), html=True), name="dashboard")

app.mount("/outputs", StaticFiles(directory=str(settings.output_dir)), name="outputs")
