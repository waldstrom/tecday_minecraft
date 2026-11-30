"""Local-only HTTP API and the self-contained browser dashboard."""
from __future__ import annotations

import importlib.metadata
import os
import shutil
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import Scope

from . import __version__
from .jobs import ACTIVE, JobManager
from .models import AssetSelection, PathSettings, ProjectSettings, WorkflowSettings
from .store import Store, now
from .tlm_bootstrap import ACTIVE as TLM_ACTIVE, TlmBootstrap

DEPENDENCIES = {
    "FastAPI": "fastapi", "NumPy": "numpy", "Rasterio": "rasterio",
    "GeoPandas": "geopandas", "Shapely": "shapely", "PyProj": "pyproj",
    "Pyogrio": "pyogrio", "DXF": "ezdxf", "Pillow": "Pillow",
}


class DashboardFiles(StaticFiles):
    """Serve bundled web assets with the same MIME types on every computer."""

    content_types = {
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
    }

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if isinstance(response, FileResponse):
            content_type = self.content_types.get(Path(response.path).suffix.lower())
            if content_type:
                response.headers["Content-Type"] = content_type
        # Revalidate after updating the local checkout, including on a 304.
        response.headers["Cache-Control"] = "no-cache"
        return response


def dependency_versions():
    result = {}
    for label, distribution in DEPENDENCIES.items():
        try:
            result[label] = {"available": True, "version": importlib.metadata.version(distribution)}
        except importlib.metadata.PackageNotFoundError:
            result[label] = {"available": False, "version": None}
    return result


def create_app(data_dir: Path, shutdown_callback=None, shutdown_token: str | None = None) -> FastAPI:
    store = Store(data_dir)
    jobs = JobManager(store)
    tlm = TlmBootstrap(store)

    @asynccontextmanager
    async def lifespan(app):
        yield
        jobs.shutdown()
        tlm.shutdown()

    app = FastAPI(title="GeoCraft Studio", version=__version__, lifespan=lifespan)
    app.state.store, app.state.jobs = store, jobs
    app.state.tlm = tlm
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"]
    )

    @app.middleware("http")
    async def local_requests_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin:
            source = urlsplit(origin)
            target = urlsplit(str(request.url))
            if (source.scheme not in ("http", "https")
                    or source.scheme != target.scheme
                    or source.hostname not in ("localhost", "127.0.0.1", "::1", "testserver")
                    or source.netloc != target.netloc):
                return JSONResponse({"detail": "Nur Aufrufe vom lokalen Dashboard sind erlaubt."}, status_code=403)
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "Cross-site-Aufruf abgelehnt."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
            "base-uri 'self'; frame-ancestors 'none'"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def project_or_404(project_id: str) -> dict:
        project = store.get("projects", project_id)
        if not project:
            raise HTTPException(404, "Projekt nicht gefunden.")
        return project

    def ensure_idle(project_id: str):
        active = jobs.active()
        if active and active["project_id"] == project_id:
            raise HTTPException(409, "Projekt wird gerade bearbeitet. Zuerst den Auftrag beenden.")

    def start(project: dict, kind: str, assets=None):
        try:
            # Serialize the two download entry points through the queued-state
            # publication. Neither request can slip between check and submit.
            with tlm.lock:
                if jobs.active():
                    raise RuntimeError("Es läuft bereits ein Auftrag. Bitte abschließen oder abbrechen.")
                bootstrap = tlm.status()
                if bootstrap["status"] in TLM_ACTIVE:
                    selected = list(assets or [])
                    options = project.get("_workflow_options", {})
                    selected_ids = options.get("asset_ids", [])
                    selected += [asset for asset in (project.get("plan") or {}).get("assets", [])
                                 if asset.get("id") in selected_ids]
                    if any(asset.get("dataset") == "tlm" for asset in selected):
                        raise RuntimeError("Das Landschaftspaket wird bereits im Hintergrund geladen. "
                                           "Du kannst die Welt zunächst ohne diesen zusätzlichen Download bauen.")
                    if kind == "workflow":
                        # Do not let the older project-specific national-download
                        # switch start a second copy alongside first-run setup.
                        project.setdefault("_workflow_options", {})["allow_national_download"] = False
                previous_plan = project.get("plan")
                if tlm.attach(project):
                    if "asset_ids" in project.get("_workflow_options", {}):
                        # Explicit reviewed selections refer to the existing plan;
                        # workflow_assets will filter the now-reused TLM itself.
                        project["plan"] = previous_plan
                    saved = {key: value for key, value in project.items() if key != "_workflow_options"}
                    store.put("projects", saved)
                return jobs.submit(project, kind, assets)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    def selected_assets(project: dict, selection: AssetSelection):
        if not project.get("plan"):
            raise HTTPException(409, "Zuerst einen Downloadplan erstellen.")
        by_id = {asset["id"]: asset for asset in project["plan"]["assets"]}
        if not selection.asset_ids:
            raise HTTPException(422, "Bitte mindestens eine Datei im Downloadplan auswählen.")
        if any(key not in by_id for key in selection.asset_ids):
            raise HTTPException(422, "Die Auswahl gehört nicht zum aktuellen Downloadplan.")
        return [by_id[key] for key in dict.fromkeys(selection.asset_ids)]

    def artifact_path(project_id: str, relative: str) -> Path:
        project_or_404(project_id)
        base = (store.project_dir(project_id) / "output").resolve()
        path = (base / relative).resolve()
        if path == base or not path.is_relative_to(base) or not path.is_file():
            raise HTTPException(404, "Datei nicht gefunden.")
        return path

    def result_artifact(project_id: str, value: str) -> Path:
        base = (store.project_dir(project_id) / "output").resolve()
        path = Path(value)
        if path.is_absolute():
            try:
                value = path.resolve().relative_to(base).as_posix()
            except ValueError as exc:
                raise HTTPException(404, "Ungültiger Ausgabepfad.") from exc
        return artifact_path(project_id, value)

    @app.get("/api/status")
    def status():
        disk = shutil.disk_usage(store.root)
        return {
            "application": "geocraft-studio", "version": __version__,
            "data_dir": str(store.root), "dependencies": dependency_versions(),
            "active_job": jobs.active(), "free_disk_bytes": disk.free,
            "python": sys.version.split()[0], "minecraft_target": "Java 1.20.4",
            "export_targets": ["Bedrock 1.20.50+ (.mcworld)", "Java 1.20.4 (.zip)"],
            "max_grid_size": 4096, "demo_available": True,
            "procedural_modes": ["classic", "lush", "adventure"],
            "game_modes": ["creative", "survival"],
            "rtx_export": "experimental",
        }

    @app.get("/api/projects")
    def list_projects(summary: bool = False):
        return store.project_choices() if summary else store.list("projects")

    @app.get("/api/tlm/status")
    def tlm_status():
        return tlm.status()

    @app.post("/api/tlm/download")
    def tlm_download():
        try:
            with tlm.lock:
                active = jobs.active()
                if active and active.get("national_tlm_download"):
                    raise RuntimeError("Dein laufender Weltauftrag lädt das Landschaftspaket bereits. "
                                       "Es wird anschließend auch für andere Welten wiederverwendet.")
                return tlm.start()
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/tlm/cancel")
    def tlm_cancel():
        return tlm.cancel()

    @app.get("/api/sources")
    def sources():
        from .sources import get_source_catalog
        return get_source_catalog()

    @app.get("/api/map/preview")
    def map_image(bbox: str, layer: str = "orthophoto", size: int = 768):
        from .maps import map_preview
        try:
            content = map_preview(bbox, layer, size)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(502, f"Kartenvorschau nicht erreichbar: {exc}") from exc
        return Response(content=content, media_type="image/png",
                        headers={"X-Map-CRS": "EPSG:2056", "X-Map-Source": "geo.admin.ch WMS"})

    @app.post("/api/projects", status_code=201)
    def new_project(settings: ProjectSettings):
        project = store.create_project(settings.model_dump())
        if tlm.attach(project):
            store.put("projects", project)
        return project

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str):
        return project_or_404(project_id)

    @app.patch("/api/projects/{project_id}")
    def update_project(project_id: str, values: dict):
        project = project_or_404(project_id)
        ensure_idle(project_id)
        allowed = set(ProjectSettings.model_fields)
        if set(values) - allowed:
            raise HTTPException(422, "Nur Projekteinstellungen können hier geändert werden.")
        from pydantic import ValidationError
        try:
            settings = ProjectSettings(**({k: project[k] for k in allowed if k in project} | values))
        except ValidationError as exc:
            raise HTTPException(422, str(exc)) from exc
        changed_area = any(k in values and values[k] != project.get(k)
                           for k in ("bbox_lv95", "datasets", "resolution", "orthophoto_year"))
        changed_semantics = any(k in values and values[k] != project.get(k)
                               for k in ("bbox_lv95", "semantic_sources"))
        project.update(settings.model_dump(), updated_at=now())
        if changed_area:
            project["plan"] = None
        if changed_semantics:
            project["semantic_data"] = None
        return store.put("projects", project)

    @app.get("/api/places")
    def places(q: str):
        if not 2 <= len(q.strip()) <= 200:
            raise HTTPException(422, "Bitte einen Ortsnamen mit 2 bis 200 Zeichen eingeben.")
        from .catalog import search_place
        try:
            return {"results": search_place(q.strip())}
        except Exception as exc:
            raise HTTPException(502, f"Ortssuche nicht erreichbar: {exc}") from exc

    @app.post("/api/projects/{project_id}/plan")
    def make_plan(project_id: str):
        project = project_or_404(project_id)
        ensure_idle(project_id)
        if project["demo"]:
            raise HTTPException(422, "Die Offline-Demo benötigt keine Downloads.")
        from .workflow import plan_project
        try:
            tlm.attach(project)
            plan = plan_project(project)
        except Exception as exc:
            raise HTTPException(502, f"Downloadplan konnte nicht erstellt werden: {exc}") from exc
        project.update(plan=plan, updated_at=now())
        store.put("projects", project)
        return plan

    @app.post("/api/projects/{project_id}/workflow")
    def workflow(project_id: str, options: WorkflowSettings):
        project = project_or_404(project_id)
        ensure_idle(project_id)
        if options.asset_ids:
            selected_assets(project, options)
        # Preserve whether asset_ids was supplied, including an explicit [].
        project = dict(project, _workflow_options=options.model_dump(exclude_unset=True))
        return start(project, "workflow")

    @app.get("/api/projects/{project_id}/relief")
    def project_relief(project_id: str):
        from .processing import preview_relief
        project = project_or_404(project_id)
        try:
            return preview_relief(project)
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/projects/{project_id}/map-layers")
    def project_layers(project_id: str):
        from .project_maps import map_layers
        return map_layers(project_or_404(project_id))

    @app.get("/api/projects/{project_id}/map-data")
    def project_layer_data(project_id: str, layer: str, bbox: str, size: int = 768):
        from .project_maps import project_map_data
        project = project_or_404(project_id)
        try:
            data, media_type = project_map_data(project, layer, bbox, size)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(500, f"Lokale Kartenebene konnte nicht gelesen werden: {exc}") from exc
        if isinstance(data, bytes):
            return Response(data, media_type=media_type, headers={"X-Map-CRS": "EPSG:2056"})
        return JSONResponse(data, media_type=media_type, headers={"X-Map-CRS": "EPSG:2056"})

    @app.post("/api/projects/{project_id}/download")
    def download(project_id: str, selection: AssetSelection):
        project = project_or_404(project_id)
        return start(project, "download", selected_assets(project, selection))

    @app.post("/api/projects/{project_id}/run")
    def run(project_id: str, selection: AssetSelection):
        project = project_or_404(project_id)
        assets = selected_assets(project, selection) if selection.asset_ids else []
        if not assets and not project["paths"].get("dem") and not project["demo"]:
            raise HTTPException(422, "Zuerst Höhenmodell herunterladen oder einen lokalen GeoTIFF-Pfad angeben.")
        return start(project, "run", assets)

    @app.post("/api/projects/{project_id}/process")
    def process(project_id: str):
        project = project_or_404(project_id)
        if not project["paths"].get("dem") and not project["demo"]:
            raise HTTPException(422, "Zuerst Höhenmodell herunterladen oder einen lokalen GeoTIFF-Pfad angeben.")
        return start(project, "process")

    @app.post("/api/demo")
    def demo():
        if jobs.active():
            raise HTTPException(409, "Es läuft bereits ein Auftrag.")
        settings = ProjectSettings(
            name="GeoCraft Demo · Alpendorf", demo=True, datasets=[],
            bbox_lv95=[2611000, 1267000, 2611256, 1267256], resolution=2,
            color_mode="semantic", color_roofs=False,
        )
        project = store.create_project(settings.model_dump())
        return {"project": project, "job": start(project, "demo")}

    @app.get("/api/projects/{project_id}/files")
    def files(project_id: str):
        project = project_or_404(project_id)
        return {"paths": project["paths"], "download_manifest": project.get("download_manifest")}

    @app.post("/api/projects/{project_id}/paths")
    def update_paths(project_id: str, settings: PathSettings):
        project = project_or_404(project_id)
        ensure_idle(project_id)
        checked = {}
        for category, values in settings.paths.items():
            checked[category] = []
            for value in values:
                if not value or "\x00" in value:
                    raise HTTPException(422, "Ungültiger Dateipfad.")
                path = Path(value.strip().strip('"')).expanduser()
                if not path.is_absolute() or not path.exists():
                    raise HTTPException(422, f"Lokaler absoluter Pfad nicht gefunden: {value}")
                if path.suffix.lower() == ".dwg":
                    raise HTTPException(422, "DWG benötigt einen proprietären Konverter. Bitte FileGDB, DXF oder GeoPackage verwenden.")
                checked[category].append(str(path.resolve()))
        project["paths"].update(checked)
        project["updated_at"] = now()
        return store.put("projects", project)

    @app.get("/api/jobs")
    def list_jobs(project_id: str | None = None, limit: int = 100):
        return store.latest_jobs(project_id=project_id, limit=max(1, min(limit, 100)))

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        job = store.get("jobs", job_id)
        if not job:
            raise HTTPException(404, "Auftrag nicht gefunden.")
        return job

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str):
        try:
            return jobs.cancel(job_id)
        except KeyError as exc:
            raise HTTPException(404, "Auftrag nicht gefunden.") from exc

    @app.get("/api/artifacts/{project_id}/{relative_path:path}")
    def artifact(project_id: str, relative_path: str):
        path = artifact_path(project_id, relative_path)
        return FileResponse(path, filename=path.name)

    @app.get("/api/projects/{project_id}/preview")
    def preview(project_id: str):
        project = project_or_404(project_id)
        path = project.get("result", {}).get("preview") if project.get("result") else None
        if not path:
            raise HTTPException(404, "Noch keine Vorschau vorhanden.")
        return FileResponse(result_artifact(project_id, path), media_type="image/png")

    @app.get("/api/projects/{project_id}/download-world")
    def download_world(project_id: str):
        project = project_or_404(project_id)
        result = project.get("result") or {}
        path = result.get("world_zip")
        if not path:
            raise HTTPException(404, "Für dieses Projekt wurde noch keine Welt erstellt.")
        return FileResponse(
            result_artifact(project_id, path),
            media_type="application/zip", filename=Path(path).name,
        )

    @app.get("/api/projects/{project_id}/download-bedrock")
    def download_bedrock(project_id: str):
        project = project_or_404(project_id)
        result = project.get("result") or {}
        path = result.get("world_mcworld")
        if not path:
            raise HTTPException(404, "Für dieses Projekt wurde noch keine .mcworld erstellt.")
        return FileResponse(result_artifact(project_id, path), media_type="application/octet-stream",
                            filename=Path(path).name)

    @app.get("/api/projects/{project_id}/download-rtx")
    def download_rtx(project_id: str):
        project = project_or_404(project_id)
        path = (project.get("result") or {}).get("world_rtx_mcworld")
        if not path:
            raise HTTPException(404, "Für dieses Projekt wurde keine experimentelle RTX-Welt erstellt.")
        return FileResponse(result_artifact(project_id, path), media_type="application/octet-stream",
                            filename=Path(path).name)

    @app.get("/api/projects/{project_id}/download-mcpack")
    def download_mcpack(project_id: str):
        project = project_or_404(project_id)
        path = (project.get("result") or {}).get("rtx_mcpack")
        if not path:
            raise HTTPException(404, "Für dieses Projekt wurde kein RTX-Resource-Pack erstellt.")
        return FileResponse(result_artifact(project_id, path), media_type="application/octet-stream",
                            filename=Path(path).name)

    @app.post("/api/projects/{project_id}/open-output")
    def open_output(project_id: str):
        project_or_404(project_id)
        path = store.project_dir(project_id) / "output"
        path.mkdir(exist_ok=True)
        try:
            if sys.platform == "win32":
                os.startfile(str(path))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            raise HTTPException(500, f"Ordner bitte manuell öffnen: {path}") from exc
        return {"path": str(path)}

    @app.post("/api/shutdown")
    def shutdown(request: Request):
        import secrets
        if not shutdown_token or not secrets.compare_digest(
            request.headers.get("X-GeoCraft-Token", ""), shutdown_token
        ):
            raise HTTPException(403, "Ungültiges Dienst-Token.")
        jobs.shutdown()
        tlm.shutdown()
        if shutdown_callback:
            shutdown_callback()
        return {"message": "Dienst wird beendet."}

    web = Path(__file__).parent / "web"
    app.mount("/static", DashboardFiles(directory=web), name="static")
    app.mount("/", DashboardFiles(directory=web, html=True), name="dashboard")
    return app
