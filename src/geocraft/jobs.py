"""One background worker, persistent progress, cooperative cancellation."""
from __future__ import annotations

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from .store import Store, now

LOG = logging.getLogger(__name__)
ACTIVE = {"queued", "running", "cancelling"}


def _requests_national_tlm(project: dict, kind: str, assets: list[dict]) -> bool:
    """Expose national-download intent before the worker starts planning."""
    if kind in ("download", "run"):
        return any(asset.get("dataset") == "tlm" for asset in assets)
    if kind != "workflow" or project.get("demo"):
        return False
    options = project.get("_workflow_options", {})
    if options.get("reuse_local", True) and any(
            Path(path).exists() for path in project.get("paths", {}).get("tlm", [])):
        return False
    if "asset_ids" in options:
        return any(asset.get("dataset") == "tlm" and asset.get("id") in options["asset_ids"]
                   for asset in (project.get("plan") or {}).get("assets", []))
    return "tlm" in project.get("datasets", []) and options.get("allow_national_download", False)


class JobManager:
    def __init__(self, store: Store):
        self.store = store
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="geocraft")
        self.lock = threading.RLock()
        self.cancel_events: dict[str, threading.Event] = {}

    def active(self) -> dict | None:
        return next(iter(self.store.latest_jobs(active_only=True, limit=1)), None)

    def submit(self, project: dict, kind: str, assets: list[dict] | None = None) -> dict:
        with self.lock:
            if self.active():
                raise RuntimeError("Es läuft bereits ein Auftrag. Bitte abschließen oder abbrechen.")
            job = dict(
                id=uuid4().hex, project_id=project["id"], kind=kind,
                status="queued", progress=0, message="Auftrag vorbereitet",
                created_at=now(), started_at=None, finished_at=None,
                logs=[], result=None, error=None,
                national_tlm_download=_requests_national_tlm(project, kind, assets or []),
            )
            self.store.put("jobs", job)
            self.cancel_events[job["id"]] = threading.Event()
            self.pool.submit(self._execute, job["id"], project, assets or [])
            return job

    def cancel(self, job_id: str) -> dict:
        with self.lock:
            job = self.store.get("jobs", job_id)
            if not job:
                raise KeyError(job_id)
            if job["status"] in ACTIVE:
                self.cancel_events.setdefault(job_id, threading.Event()).set()
                job.update(status="cancelling", message="Abbruch angefordert; sicherer Arbeitsschritt wird beendet.")
                self.store.put("jobs", job)
            return job

    def _update(self, job_id: str, **fields):
        with self.lock:
            job = self.store.get("jobs", job_id)
            job.update(fields)
            self.store.put("jobs", job)

    def _progress(self, job_id: str, percent: float, message: str):
        with self.lock:
            job = self.store.get("jobs", job_id)
            message = str(message)
            if not job["logs"] or job["logs"][-1]["message"] != message:
                job["logs"].append({"time": now(), "message": message})
                job["logs"] = job["logs"][-1200:]
                log_dir = self.store.project_dir(job["project_id"]) / "logs"
                log_dir.mkdir(exist_ok=True)
                with (log_dir / f"{job_id}.jsonl").open("a", encoding="utf-8") as fp:
                    fp.write(json.dumps(job["logs"][-1], ensure_ascii=False) + "\n")
            job["progress"] = round(max(0.0, min(100.0, float(percent))), 1)
            job["message"] = message
            self.store.put("jobs", job)
        LOG.info("%s %.1f%% %s", job_id[:8], percent, message)

    def _execute(self, job_id: str, project: dict, assets: list[dict]):
        event = self.cancel_events[job_id]
        root = self.store.project_dir(project["id"])
        data_dir, output_dir = root / "data", root / "output"
        data_dir.mkdir(exist_ok=True)
        output_dir.mkdir(exist_ok=True)
        job = self.store.get("jobs", job_id)
        kind = job["kind"]
        self._update(job_id, status="running", started_at=now())

        def progress(p, message):
            self._progress(job_id, p, message)

        try:
            if event.is_set():
                raise RuntimeError("Abgebrochen")
            workflow_options = project.pop("_workflow_options", {})
            if kind == "workflow" and not project.get("demo"):
                from .workflow import workflow_assets
                plan, assets = workflow_assets(project, workflow_options, progress)
                fresh = self.store.get("projects", project["id"])
                fresh.update(plan=plan, updated_at=now())
                self.store.put("projects", fresh)
                project = fresh
                for warning in plan.get("workflow_warnings", []):
                    progress(4, warning)
            if kind in ("download", "run", "workflow") and assets:
                from .downloads import download_assets
                factor = 0.40 if kind == "workflow" else 0.45 if kind == "run" else 1.0
                download_offset = 5 if kind == "workflow" else 0
                result = download_assets(
                    assets, data_dir,
                    lambda p, m: progress(download_offset + float(p) * factor, m), event.is_set
                )
                fresh = self.store.get("projects", project["id"])
                for category, paths in result.get("paths", {}).items():
                    fresh["paths"][category] = list(dict.fromkeys(
                        fresh["paths"].get(category, []) + [str(p) for p in paths]
                    ))
                fresh["download_manifest"] = result.get("manifest_path")
                fresh["download_warnings"] = result.get("warnings", [])
                fresh["updated_at"] = now()
                self.store.put("projects", fresh)
                project = fresh
                if kind == "download":
                    self._update(job_id, result=_jsonable(result))
            if event.is_set():
                raise RuntimeError("Abgebrochen")
            if kind == "workflow":
                from .workflow import prepare_semantic_sources
                semantic_data = prepare_semantic_sources(project, data_dir,
                    reuse_local=workflow_options.get("reuse_local", True), progress=progress, cancelled=event.is_set)
                fresh = self.store.get("projects", project["id"])
                fresh["semantic_data"] = semantic_data
                self.store.put("projects", fresh)
                project = fresh
            if kind in ("process", "run", "demo", "workflow"):
                from .processing import process_project
                offset = 52.0 if kind == "workflow" else 45.0 if kind == "run" and assets else 0.0
                scale = (100.0 - offset) / 100.0
                result = process_project(
                    project, data_dir, output_dir,
                    lambda p, m: progress(offset + float(p) * scale, m), event.is_set
                )
                result = _jsonable(result)
                artifact_root = Path(result.get("preview", output_dir / "preview.png")).parent
                if not artifact_root.resolve().is_relative_to(output_dir.resolve()):
                    raise RuntimeError("Ausgabeverzeichnis liegt außerhalb des Projekts.")
                result["artifacts"] = [
                    {"name": p.name, "path": p.relative_to(output_dir).as_posix()}
                    for p in sorted(artifact_root.iterdir())
                    if p.is_file() and not p.name.startswith(".") and not p.name.endswith(".part")
                ]
                fresh = self.store.get("projects", project["id"])
                fresh.update(result=result, updated_at=now())
                self.store.put("projects", fresh)
                self._update(job_id, result=result)
            if event.is_set():
                raise RuntimeError("Abgebrochen")
            progress(100, "Download abgeschlossen" if kind == "download" else "Minecraft-Welt erstellt")
            self._update(job_id, status="completed", finished_at=now())
        except Exception as exc:
            cancelled = event.is_set()
            LOG.exception("Job %s failed", job_id)
            self._update(
                job_id, status="cancelled" if cancelled else "failed",
                finished_at=now(), error=None if cancelled else f"{type(exc).__name__}: {exc}",
                message="Auftrag abgebrochen. Downloads können erneut gestartet werden."
                if cancelled else str(exc),
            )

    def shutdown(self):
        for event in self.cancel_events.values():
            event.set()
        self.pool.shutdown(wait=False, cancel_futures=True)


def _jsonable(value):
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "item"):
        return value.item()
    return value
