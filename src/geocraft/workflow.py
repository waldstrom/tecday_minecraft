"""Reproducible one-action workflow, with local references taking precedence."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path


def semantic_extent_warning(project: dict) -> str | None:
    """Warn early when optional identify queries exceed their safe AOI limit."""
    if project.get("demo") or not any(s != "osm_waterways" for s in project.get("semantic_sources", [])):
        return None
    from .semantic_sources import MAX_AOI_METRES
    x_min, y_min, x_max, y_max = project["bbox_lv95"]
    if max(x_max - x_min, y_max - y_min) <= MAX_AOI_METRES:
        return None
    return (
        f"Amtliche Zusatzabfragen übersprungen: Ausschnitt größer als "
        f"{MAX_AOI_METRES} m. Die Minecraft-Welten werden ohne diese optionalen "
        "Objekte erstellt; für die Zusatzquellen ein kleineres Gebiet wählen."
    )


def _source_receipt(path: str, receipts: dict) -> dict:
    """Find a download receipt for an extracted member or a window raster."""
    if path in receipts:
        return receipts[path]
    candidate = Path(path)
    sidecar = candidate.with_name(candidate.name + ".asset.json")
    try:
        if sidecar.stat().st_size <= 1024 * 1024:
            record = json.loads(sidecar.read_text(encoding="utf-8"))
            return record if isinstance(record, dict) else {}
    except (OSError, ValueError, TypeError):
        pass
    return {}


def _building_tile_footprint(receipt: dict):
    """Return a catalogued building tile's LV95 extent, if known."""
    from shapely.geometry import box
    bounds = receipt.get("extracted_bbox_lv95") or receipt.get("bbox_lv95")
    if bounds is None and receipt.get("bbox_wgs84") is not None:
        from pyproj import Transformer
        wgs84 = receipt["bbox_wgs84"]
        if not isinstance(wgs84, (list, tuple)) or len(wgs84) != 4:
            return None
        try:
            bounds = Transformer.from_crs(4326, 2056, always_xy=True).transform_bounds(
                *map(float, wgs84), densify_pts=21)
        except (ValueError, TypeError):
            return None
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        return None
    try:
        x0, y0, x1, y1 = map(float, bounds)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x0, y0, x1, y1)) or x1 <= x0 or y1 <= y0:
        return None
    return box(x0, y0, x1, y1)


def _reusable_buildings(project, paths, receipts):
    """Check both the tile footprint and real building geometry at the requested location."""
    from contextlib import closing
    from shapely.geometry import box
    from shapely.ops import unary_union
    from .processing import _vector_features

    bounds = project["bbox_lv95"]
    aoi = box(*bounds)
    tiles, matching = [], []
    has_tile, unverified_tile = False, False
    for path in paths:
        receipt = _source_receipt(path, receipts)
        official = receipt.get("dataset") == "buildings"
        footprint = _building_tile_footprint(receipt) if official else None
        if footprint is not None and not footprint.intersects(aoi):
            continue
        if official:
            has_tile = True
            if footprint is None:
                unverified_tile = True
            else:
                tiles.append(footprint)
        # An old project or a manual reference may have no surviving receipt.
        # Query its spatial index rather than counting an existing path as coverage.
        with closing(_vector_features([path], "buildings", bounds, [], None,
                                      project.get("paths", {}).get("tlm", []),
                                      overview=True, footprints_only=True)) as features:
            if any(f["geometry"].geom_type in ("Polygon", "MultiPolygon", "GeometryCollection")
                   and not f["geometry"].is_empty for f in features):
                matching.append(path)
    if has_tile and (unverified_tile or not tiles or not unary_union(tiles).buffer(.01).covers(aoi)):
        return []
    return matching


def reusable_sources(project: dict) -> dict[str, list[str]]:
    """References stay in place. They are neither copied nor downloaded again."""
    result = {}
    receipts = {}
    if set(project.get("datasets", [])) & {"orthophoto", "buildings", "vegetation", "forest_mix", "habitat"}:
        from .orthophoto import read_receipts
        receipts = read_receipts(project.get("download_manifest"))
    for dataset in project.get("datasets", []):
        candidates = project.get("paths", {}).get(dataset, [])
        valid = [str(Path(p).resolve()) for p in candidates if Path(p).exists()]
        if valid and dataset == "orthophoto" and project.get("orthophoto_year") is not None:
            from .orthophoto import source_record
            cutoff = int(project["orthophoto_year"])
            # Undated inputs can still be sampled as fallback by the processor,
            # but cannot certify coverage for a requested historical year.
            valid = [
                path for path in valid
                if (year := source_record(Path(path), receipts)["acquisition_year"]) is not None
                and year <= cutoff
            ]
        if valid and dataset in ("vegetation", "forest_mix", "habitat"):
            # Generated AOI windows are already resampled/rasterized at their
            # original grid size. A finer project needs a fresh window query.
            requested_resolution = float(project.get("resolution", 0))
            eligible = []
            for path in valid:
                receipt = _source_receipt(path, receipts)
                if (receipt.get("dataset") == dataset
                        and receipt.get("download_mode") in ("cog_window", "feature_window")):
                    try:
                        source_resolution = float(receipt.get("resolution_m", receipt.get("resolution")))
                    except (ValueError, TypeError):
                        continue
                    if not math.isfinite(source_resolution) or source_resolution > requested_resolution + 1e-9:
                        continue
                eligible.append(path)
            valid = eligible
        if valid and dataset in ("dem", "orthophoto", "surface", "bathymetry", "vegetation", "forest_mix", "habitat"):
            try:
                import rasterio
                from pyproj import Transformer
                from shapely.geometry import box
                from shapely.ops import unary_union
                footprints = []
                for path in valid:
                    with rasterio.open(path) as source:
                        if source.crs:
                            bounds = Transformer.from_crs(source.crs, 2056, always_xy=True).transform_bounds(*source.bounds)
                            footprints.append(box(*bounds))
                if footprints and not unary_union(footprints).buffer(.01).covers(box(*project["bbox_lv95"])):
                    valid = []
            except Exception:
                # Let the processor report a broken explicit input precisely.
                # Do not silently replace it with an unrequested download.
                pass
        if valid and dataset == "buildings":
            valid = _reusable_buildings(project, valid, receipts)
        if valid:
            result[dataset] = valid
    # A referenced TLM is also useful when the checkbox is off: existing files
    # remain processing inputs, while the checkbox requests additional downloads.
    tlm = [str(Path(p).resolve()) for p in project.get("paths", {}).get("tlm", []) if Path(p).exists()]
    if tlm:
        result["tlm"] = tlm
    return result


def plan_project(project: dict, *, reuse_local=True) -> dict:
    from .catalog import build_download_plan
    reused = reusable_sources(project) if reuse_local else {}
    datasets = [d for d in project.get("datasets", []) if d not in reused]
    options = {}
    if project.get("orthophoto_year") is not None:
        options["orthophoto_year"] = project["orthophoto_year"]
    if datasets:
        plan = build_download_plan(project["bbox_lv95"], datasets, project["resolution"], **options)
    else:
        plan = {"assets": [], "warnings": [], "datasets": [], "dataset_status": {}}
    warning = semantic_extent_warning(project)
    if warning:
        plan.setdefault("warnings", []).append(warning)
    plan["local_sources"] = reused
    if "buildings" in reused:
        plan["building_coverage_checked"] = True
    elif reuse_local and "buildings" in datasets and project.get("paths", {}).get("buildings"):
        plan.setdefault("warnings", []).insert(0, "Die verknüpften Gebäudedateien liefern keine "
            "bestätigte Abdeckung für diesen Ausschnitt. Der Datenplan sucht passende swissBUILDINGS3D-Kacheln.")
    plan.setdefault("dataset_status", {}).update({
        key: {"status": "local", "asset_count": 0, "path_count": len(paths)}
        for key, paths in reused.items()
    })
    plan["reuse_local"] = bool(reuse_local)
    return plan


def workflow_assets(project: dict, options: dict, progress) -> tuple[dict, list[dict]]:
    """Create a fresh plan unless the user selected exact reviewed asset IDs."""
    progress(1, "Vorhandene Dateien prüfen und Datenplan erstellen")
    selected_ids = options.get("asset_ids", [])
    if "asset_ids" in options:
        reused = reusable_sources(project) if options.get("reuse_local", True) else {}
        # An explicitly reviewed empty list means "download nothing".
        # Missing asset_ids means automatic planning.
        plan = project.get("plan") or {}
        by_id = {item["id"]: item for item in plan.get("assets", [])}
        if any(item not in by_id for item in selected_ids):
            raise ValueError("Die Dateiauswahl gehört nicht zum aktuellen Downloadplan.")
        assets = [by_id[key] for key in dict.fromkeys(selected_ids)]
    else:
        plan = plan_project(project, reuse_local=options.get("reuse_local", True))
        reused = plan["local_sources"]
        assets = plan.get("assets", [])
    assets = [a for a in assets if a.get("dataset") not in reused]
    omitted = [a for a in assets if a.get("requires_confirmation")
               and not options.get("allow_national_download", False) and a.get("id") not in selected_ids]
    assets = [a for a in assets if a not in omitted]
    plan = dict(plan)
    plan["local_sources"] = reused
    plan["workflow_warnings"] = []
    warning = semantic_extent_warning(project)
    if warning:
        plan["workflow_warnings"].append(warning)
    if omitted:
        plan["workflow_warnings"].append(
            "Landesweites swissTLM3D-Archiv ausgelassen. Eine lokale Datei referenzieren oder das Archiv im Datenplan auswählen."
        )
    for category, paths in reused.items():
        progress(3, f"{category}: {len(paths)} vorhandene Datei(en) direkt verwenden")
    return plan, assets


def prepare_semantic_sources(project: dict, data_dir: Path, *, reuse_local=True,
                             progress=None, cancelled=None) -> dict:
    """Persist exact AOI feature queries so maps and exports use the same data."""
    selections = project.get("semantic_sources", [])
    if project.get("demo") or not selections:
        return {"path": None, "sources": [], "warnings": [], "feature_count": 0}
    progress = progress or (lambda p, m: None)
    cancelled = cancelled or (lambda: False)
    warning = semantic_extent_warning(project)
    if warning:
        progress(47, warning)
        selections = [key for key in selections if key == "osm_waterways"]
        if not selections:
            return {"path": None, "sources": [], "warnings": [warning],
                    "feature_count": 0, "skipped": True}
    key = hashlib.sha256(json.dumps({"bbox": project["bbox_lv95"],
        "sources": sorted(selections), "schema": 1}, sort_keys=True).encode()).hexdigest()[:20]
    directory = Path(data_dir) / "semantics"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"aoi-{key}.geojson"
    cached = {}
    if target.is_file():
        try:
            cached = json.loads(target.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    records = {r["id"]: r for r in cached.get("sources", [])}
    pending = [key for key in selections if not reuse_local or
               records.get(key, {}).get("status") not in ("available", "possibly_truncated")]
    if not pending:
        progress(50, "Gespeicherte thematische Geodaten wiederverwenden")
        messages = list(cached.get("warnings", []))
        if warning and warning not in messages:
            messages.append(warning)
        return {"path": str(target), "sources": cached["sources"], "warnings": messages,
                "feature_count": len(cached.get("features", [])), "reused": True}
    from .semantic_sources import fetch_semantic_features
    progress(47, "Thematische Geodaten für den Ausschnitt abrufen")
    response = fetch_semantic_features(project["bbox_lv95"], pending, cancelled=cancelled)
    keep = set(selections) - set(pending)
    for i, record in enumerate(response["sources"]):
        key = record["id"]
        if record["status"] == "unavailable" and records.get(key, {}).get("status") in ("available", "possibly_truncated"):
            keep.add(key)
            response["sources"][i] = records[key]
            response["warnings"].append(f"{record['title']}: gespeicherter Stand vom {records[key].get('fetched_at', '?')} verwendet.")
    response["sources"].extend(records[key] for key in selections if key not in pending)
    response["features"]["features"].extend(f for f in cached.get("features", [])
        if f.get("properties", {}).get("_semantic_source") in keep)
    if warning:
        response["warnings"].append(warning)
    collection = dict(response["features"])
    collection.update(sources=response.get("sources", []), warnings=response.get("warnings", []),
                      bbox_lv95=project["bbox_lv95"], selected_sources=selections)
    if cancelled():
        raise InterruptedError("Verarbeitung abgebrochen.")
    from tempfile import NamedTemporaryFile
    with NamedTemporaryFile(dir=directory, suffix=".part", mode="w", encoding="utf-8", delete=False) as out:
        temporary = Path(out.name)
        try:
            json.dump(collection, out, ensure_ascii=False, allow_nan=False)
        except BaseException:
            out.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return {"path": str(target), "sources": collection["sources"], "warnings": collection["warnings"],
            "feature_count": len(collection.get("features", [])), "reused": False}
