"""Validated project settings shared by the web API and job runner."""
from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

PATH_CATEGORIES = (
    "dem", "orthophoto", "surface", "bathymetry", "vegetation", "forest_mix", "habitat", "buildings", "tlm", "landcover", "roads", "railways",
    "water", "trees", "structures",
)


class ProceduralOptions(BaseModel):
    forest_density: float = Field(default=1., ge=.25, le=6.)
    understory_density: float = Field(default=1., ge=0., le=6.)
    water_density: float = Field(default=1., ge=0., le=6.)
    cave_density: float = Field(default=1., ge=0., le=6.)
    building_detail: int = Field(default=1, ge=0, le=4)
    bridge_detail: int = Field(default=1, ge=0, le=4)
    creature_mode: Literal["default", "peaceful", "mixed", "hostile"] = "default"
    creature_density: float = Field(default=2., ge=0., le=64.)
    full_depth: bool = False
    building_cave_links: bool = False
    floor_height: Literal[0, 3, 4, 5, 6, 7, 8] = 0
    max_storeys: int = Field(default=0, ge=0, le=96)
    photo_sports: bool = True
    photo_large_areas: bool = False
    photo_area_m2: int = Field(default=2500, ge=100, le=1000000)

    @property
    def custom_storeys(self):
        return self.building_detail > 1 or self.floor_height != 0 or self.max_storeys != 0


class ProjectSettings(ProceduralOptions):
    name: str = Field(default="Meine Minecraft-Welt", min_length=1, max_length=80)
    bbox_lv95: list[float] = Field(default_factory=lambda: [
        2611000, 1267000, 2611512, 1267512
    ], min_length=4, max_length=4)
    resolution: float = Field(default=1.0, ge=0.5, le=16.0)
    vertical_scale: float = Field(default=1.0, ge=0.1, le=10.0)
    relief_mode: Literal["auto", "fixed"] = "auto"
    base_y: int = Field(default=48, ge=-48, le=200)
    terrain_depth: int = Field(default=40, ge=1, le=64)
    max_height: int = Field(default=319, ge=64, le=319)
    datasets: list[Literal["dem", "orthophoto", "buildings", "tlm", "surface", "bathymetry", "vegetation", "forest_mix", "habitat"]] = Field(
        default_factory=lambda: ["dem", "orthophoto", "buildings", "vegetation", "forest_mix", "habitat"]
    )
    export_formats: list[Literal["bedrock", "java"]] = Field(default_factory=lambda: ["bedrock", "java"], min_length=1)
    semantic_sources: list[str] = Field(default_factory=lambda: ["osm_waterways", "wetlands", "dry_grasslands", "public_transport"], max_length=20)
    color_mode: Literal["orthophoto", "semantic"] = "orthophoto"
    material_palette: Literal["balanced", "natural"] = "balanced"
    color_roofs: bool = True
    detail_mode: Literal["classic", "lush", "adventure"] = "adventure"
    world_seed: int = Field(default=7139, ge=0, le=2147483647)
    facade_details: bool = True
    game_mode: Literal["creative", "survival"] = "creative"
    rtx_export: bool = False
    orthophoto_year: int | None = Field(default=None, ge=1900, le=2100)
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
        if width < 2 or height < 2:
            raise ValueError("Der Ausschnitt muss mindestens 2 × 2 Blöcke umfassen.")
        if width > 4096 or height > 4096 or width * height > 4096 * 4096:
            raise ValueError(
                "Maximal 4096 × 4096 Blöcke pro Projekt (High-End-Modus). "
                "Bitte Gebiet verkleinern oder Meter pro Block erhöhen."
            )
        if self.base_y - self.terrain_depth < -64:
            raise ValueError("Untergrund würde unter Minecraft Y=-64 reichen.")
        if self.base_y + 16 >= self.max_height:
            raise ValueError("Oberhalb der Basishöhe müssen mindestens 16 Blöcke frei sein.")
        self.datasets = list(dict.fromkeys(self.datasets))
        self.export_formats = list(dict.fromkeys(self.export_formats))
        self.semantic_sources = list(dict.fromkeys(self.semantic_sources))
        if self.rtx_export and "bedrock" not in self.export_formats:
            raise ValueError("RTX erfordert zusätzlich den Bedrock-Export.")
        if any(not v or len(v) > 80 or not all(c.isalnum() or c in "_-" for c in v)
               for v in self.semantic_sources):
            raise ValueError("Ungültige semantische Datenquelle.")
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


class WorkflowSettings(AssetSelection):
    reuse_local: bool = True
    allow_national_download: bool = False
