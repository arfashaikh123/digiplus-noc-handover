"""Application configuration loaded from YAML files.

Keep configuration declarative so the change-request module can re-run the
analytics with altered settings without editing Python code.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


@dataclass
class Settings:
    raw: dict[str, Any] = field(default_factory=dict)
    detection: dict[str, Any] = field(default_factory=dict)
    change_request: dict[str, Any] = field(default_factory=dict)

    @property
    def project_root(self) -> Path:
        return PROJECT_ROOT

    def path(self, value: str | Path) -> Path:
        candidate = Path(value)
        return candidate if candidate.is_absolute() else PROJECT_ROOT / candidate

    @property
    def handover_ref(self) -> str:
        return os.environ.get(
            "DIGIPLUS_HANDOVER_REF",
            self.raw.get("project", {}).get("handover_ref", "NOC-5900"),
        )

    @property
    def kpi_path(self) -> Path:
        return self.path(os.environ.get("DIGIPLUS_KPI_PATH", self.raw["data"]["kpi_path"]))

    @property
    def cells_path(self) -> Path:
        return self.path(os.environ.get("DIGIPLUS_CELLS_PATH", self.raw["data"]["cells_path"]))

    @property
    def maintenance_path(self) -> Path:
        return self.path(
            os.environ.get("DIGIPLUS_MAINTENANCE_PATH", self.raw["data"]["maintenance_path"])
        )

    @property
    def state_path(self) -> Path:
        return self.path(
            os.environ.get(
                "DIGIPLUS_STATE",
                self.raw.get("storage", {}).get("state_path", "output/state.pkl.gz"),
            )
        )

    @property
    def output_dir(self) -> Path:
        return self.path(os.environ.get("DIGIPLUS_OUTPUT", self.raw["output"]["directory"]))

    @property
    def feed_start(self) -> str:
        return self.raw["data"]["feed_start_utc"]

    @property
    def expected_intervals(self) -> int:
        return int(self.raw["data"]["expected_intervals"])

    @property
    def interval_minutes(self) -> int:
        return int(self.raw["data"]["interval_minutes"])

    @property
    def sleep_config(self) -> dict[str, Any]:
        return self.detection.get("sleeping_cells", {})

    @property
    def require_change_request(self) -> bool:
        return os.environ.get("DIGIPLUS_REQUIRE_CHANGE_REQUEST", "0") == "1"

    @property
    def auto_run(self) -> bool:
        return os.environ.get("DIGIPLUS_AUTO_RUN", "0") == "1"


def load_settings(
    pipeline_path: Path | None = None,
    detection_path: Path | None = None,
    change_request_path: Path | None = None,
) -> Settings:
    pipeline_path = pipeline_path or Path(
        os.environ.get("DIGIPLUS_PIPELINE_CONFIG", CONFIG_DIR / "pipeline.yaml")
    )
    detection_path = detection_path or Path(
        os.environ.get("DIGIPLUS_DETECTION_CONFIG", CONFIG_DIR / "detection.yaml")
    )
    change_request_path = change_request_path or Path(
        os.environ.get("DIGIPLUS_CHANGE_CONFIG", CONFIG_DIR / "change_request.yaml")
    )
    return Settings(
        raw=_load_yaml(pipeline_path),
        detection=_load_yaml(detection_path),
        change_request=_load_yaml(change_request_path),
    )


settings = load_settings()
