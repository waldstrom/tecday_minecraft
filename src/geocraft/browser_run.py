"""Run the shared download and export pipeline inside one dedicated browser worker."""
import json
import math
from pathlib import Path
import zipfile

from .models import PathSettings, ProjectSettings
from .processing import process_project

MAX_LOCAL_ZIP_BYTES = 512 * 1024**2
MAX_LOCAL_ZIP_FILES = 20000
MAX_DOWNLOAD_BYTES = 512 * 1024**2


def run(payload_json, progress, *, work_dir="/work"):
    payload = json.loads(payload_json)
    source = payload.get("source")
    if source not in {"online", "local", "demo"}:
        raise ValueError("Unbekannte Datenquelle. Online, lokal oder Demo wählen.")
    project = ProjectSettings.model_validate({**payload["project"], "demo": source == "demo"}).model_dump()
    # Local and demo jobs must never initiate remote semantic-source requests.
    if source != "online":
        project["semantic_sources"] = []
    x0, y0, x1, y1 = project["bbox_lv95"]
    if max(math.ceil((x1-x0)/project["resolution"]), math.ceil((y1-y0)/project["resolution"])) > 1024:
        raise ValueError("Browserlimit: maximal 1024 × 1024 Blöcke.")
    paths = PathSettings(paths=payload.get("paths", {})).paths
    paths = {} if source == "demo" else {key: list(dict.fromkeys(names)) for key, names in paths.items()}
    project.update(paths=paths)
    # The worker holds extracted data in memory. Apply the budget to all selected
    # archives together, before creating even the first extraction directory.
    total_bytes = total_files = 0
    for names in paths.values():
        for name in names:
            if Path(name).suffix.lower() == ".zip":
                with zipfile.ZipFile(name) as archive:
                    infos = archive.infolist()
                    total_bytes += sum(info.file_size for info in infos)
                    total_files += len(infos)
                if total_bytes > MAX_LOCAL_ZIP_BYTES or total_files > MAX_LOCAL_ZIP_FILES:
                    raise ValueError("Die lokalen ZIP-Dateien überschreiten zusammen das Browserlimit "
                                     "von 512 MiB oder 20.000 Einträgen. Bitte kleinere Ausschnitte verwenden "
                                     "oder einen bereits entpackten FileGDB-Ordner zuweisen.")
    work = Path(work_dir)
    data = work / "data"
    data.mkdir(parents=True, exist_ok=True)
    from .downloads import classify_paths, safe_extract_zip
    for kind, names in paths.items():
        for index, name in enumerate(list(names)):
            if Path(name).suffix.lower() == ".zip":
                members = safe_extract_zip(Path(name), data / f"{kind}-{index}",
                                           max_unpacked_bytes=MAX_LOCAL_ZIP_BYTES, max_files=MAX_LOCAL_ZIP_FILES)
                names.remove(name)
                names.extend(classify_paths(members, kind).get(kind, []))
    paths.update({kind: list(dict.fromkeys(names)) for kind, names in paths.items()})
    if source == "local" and not paths.get("dem"):
        raise ValueError("Bitte ein lokales Höhenmodell (GeoTIFF) zuweisen.")
    automatic = source == "online"
    if automatic:
        from .workflow import workflow_assets, prepare_semantic_sources
        from .downloads import download_assets
        # Explicitly assigned inputs take precedence, including anonymous local fixtures.
        plan_project = {**project, "datasets": [k for k in project["datasets"] if not paths.get(k)]}
        plan, assets = workflow_assets(plan_project, {"allow_national_download": False}, progress)
        project["plan"] = plan
        for message in plan.get("warnings", []) + plan.get("workflow_warnings", []):
            progress(4, message)
        if assets:
            result = download_assets(assets, data, lambda p, m: progress(5 + p * .4, m),
                                     max_download_bytes=MAX_DOWNLOAD_BYTES,
                                     max_unpacked_bytes=MAX_LOCAL_ZIP_BYTES - total_bytes,
                                     max_archive_files=MAX_LOCAL_ZIP_FILES - total_files)
            for category, names in result["paths"].items():
                paths.setdefault(category, []).extend(names)
            project.update(download_manifest=result["manifest_path"], download_warnings=result["warnings"])
        project["semantic_data"] = prepare_semantic_sources(project, data, progress=progress)
    offset = 52 if automatic else 0
    result = process_project(project, data, work / "output", lambda p, m: progress(offset + p*(100-offset)/100, m))
    root = Path(result["preview"]).parent
    for warning in result.get("warnings", []):
        progress(100, warning)
    return json.dumps([str(path) for path in sorted(root.iterdir()) if path.is_file()])
