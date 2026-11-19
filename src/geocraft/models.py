"""Validated project settings shared by the web API and job runner."""
from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

PATH_CATEGORIES = (
    "dem", "buildings", "tlm", "landcover", "roads", "railways",
    "water", "trees", "structures",
)


class ProjectSettings(BaseModel):
    name: str = Field(default="Meine Minecraft-Welt", min_length=1, max_length=80)
    bbox_lv95: list[float] = Field(default_factory=lambda: [
        2611000, 1267000, 2611512, 1267512
    ], min_length=4, max_length=4)
    resolution: float = Field(default=2.0, ge=0.5, le=16.0)
    vertical_scale: float = Field(default=1.0, ge=0.1, le=10.0)
    base_y: int = Field(default=48, ge=-48, le=200)
    terrain_depth: int = Field(default=10, ge=1, le=64)
    max_height: int = Field(default=319, ge=64, le=319)
    datasets: list[Literal["dem", "buildings", "tlm"]] = Field(
        default_factory=lambda: ["dem", "buildings"]
    )
    demo: bool = False

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError("Bitte einen Weltnamen ohne Steuerzeichen eingeben.")
        return value

    @model_validator(mode="after")
    def validate_area(self):
        x0, y0, x1, y1 = self.bbox_lv95
        if not all(math.isfinite(v) for v in self.bbox_lv95):
            raise ValueError("Die Gebietskoordinaten müssen endliche Zahlen sein.")
        if x1 <= x0 or y1 <= y0:
            raise ValueError("Die obere Gebietsgrenze muss größer als die untere sein.")
        if not (2300000 <= x0 < x1 <= 3000000 and 900000 <= y0 < y1 <= 1500000):
            raise ValueError("Bitte Schweizer LV95-Koordinaten (EPSG:2056) verwenden.")
        width = math.ceil((x1 - x0) / self.resolution)
        height = math.ceil((y1 - y0) / self.resolution)
        if width > 1024 or height > 1024 or width * height > 1024 * 1024:
            raise ValueError(
                "Maximal 1024 × 1024 Blöcke pro Projekt. "
                "Bitte Gebiet verkleinern oder Meter pro Block erhöhen."
            )
        if self.base_y - self.terrain_depth < -64:
            raise ValueError("Untergrund würde unter Minecraft Y=-64 reichen.")
        if self.base_y + 16 >= self.max_height:
            raise ValueError("Oberhalb der Basishöhe müssen mindestens 16 Blöcke frei sein.")
        self.datasets = list(dict.fromkeys(self.datasets))
        return self


class PathSettings(BaseModel):
    paths: dict[str, list[str]]

    @field_validator("paths")
    @classmethod
    def validate_categories(cls, paths):
        unknown = set(paths) - set(PATH_CATEGORIES)
        if unknown:
            raise ValueError("Unbekannte Datenkategorie: " + ", ".join(sorted(unknown)))
        if sum(len(v) for v in paths.values()) > 200:
            raise ValueError("Maximal 200 Datenpfade pro Projekt.")
        return paths


class AssetSelection(BaseModel):
    asset_ids: list[str] = Field(default_factory=list, max_length=200)
