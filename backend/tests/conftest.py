"""Shared fixtures: process the real feed once, then test the published state."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "output" / "test-artifacts"

os.environ.setdefault("DIGIPLUS_STATE", str(ARTIFACTS / "state.pkl.gz"))
os.environ.setdefault("DIGIPLUS_OUTPUT", str(ARTIFACTS))
os.environ.setdefault("DIGIPLUS_AUTO_RUN", "0")

from app.config import load_settings  # noqa: E402
from app.services.pipeline_service import run_pipeline  # noqa: E402
from app.store import get_store  # noqa: E402

settings = load_settings()


@pytest.fixture(scope="session")
def settings_fixture():
    return settings


@pytest.fixture(scope="session")
def pipeline(settings_fixture):
    result = run_pipeline(
        workers=1,
        settings=settings_fixture,
        state_path=ARTIFACTS / "state.pkl.gz",
        output_dir=ARTIFACTS,
        write_outputs_flag=True,
    )
    return result


@pytest.fixture(scope="session")
def store(pipeline):
    current = get_store()
    assert current is not None
    return current


@pytest.fixture(scope="session")
def client(store):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
