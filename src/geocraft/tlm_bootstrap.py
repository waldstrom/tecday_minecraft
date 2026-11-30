"""One reusable, resumable SwissTLM download alongside the world builder.

Checking availability never contacts the network. Only ``start`` schedules a
download, after the dashboard's first-run choice or its visible countdown.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from .store import Store, now

ACTIVE = {"queued", "downloading", "cancelling"}


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _readable_vector(path: Path) -> bool:
    """Reject empty containers and incomplete extraction trees, without a scan."""
    if any(part.endswith((".extracting", ".part")) for part in path.parts):
        return False
    try:
        if path.suffix.lower() == ".gpkg" and path.is_file():
            # Read only the catalog, not millions of feature geometries. A file
            # with a .gpkg extension alone does not certify a usable dataset.
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                return db.execute(
                    "SELECT 1 FROM gpkg_contents c JOIN sqlite_master s "
                    "ON s.name=c.table_name WHERE c.data_type='features' "
                    "AND s.type='table' LIMIT 1"
                ).fetchone() is not None
        if path.suffix.lower() == ".gdb" and path.is_dir():
            import pyogrio
            return any(geometry for _, geometry in pyogrio.list_layers(path))
    except (OSError, sqlite3.Error, ImportError, ValueError, RuntimeError):
        pass
    return False


class TlmBootstrap:
    """Global disk cache with a separate single-flight download worker."""

    def __init__(self, store: Store):
        self.store = store
        self.root = store.root / "shared" / "swisstlm3d"
        self.state_file = self.root / "status.json"
        self.receipt_file = self.root / "availability.json"
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="geocraft-tlm")
        self.cancelled = threading.Event()
        self.future = None
        self.closed = False
        self.checked_at = float("-inf")
        self.validated: dict[str, tuple[tuple, bool]] = {}
        self.paths: list[str] = []
        previous = _read_json(self.state_file)
        interrupted = previous.get("status") in ACTIVE
        self.state = {
            "status": "interrupted" if interrupted else "missing",
            "available": False, "progress": 0, "paths": [],
            "message": ("Der Landschaftsdownload wurde unterbrochen. Du kannst ihn fortsetzen."
                        if interrupted else "Das Landschaftspaket ist noch nicht vorhanden."),
            "error": None, "can_download": True, "size_bytes": None,
            "updated_at": now(),
        }

    def _valid(self, value: str) -> bool:
        try:
            path = Path(value).expanduser().resolve()
            stat = path.stat()
            signature = (stat.st_size, stat.st_mtime_ns)
            cached = self.validated.get(str(path))
            if cached and cached[0] == signature:
                return cached[1]
            valid = _readable_vector(path)
            self.validated[str(path)] = (signature, valid)
            return valid
        except (OSError, TypeError, ValueError):
            return False

    def _discover(self) -> list[str]:
        candidates = list(_read_json(self.receipt_file).get("paths", []))
        # Existing references are intentionally reused in place. The original
        # country dataset can live on another disk and need not be copied.
        for project in self.store.list("projects"):
            candidates.extend(project.get("paths", {}).get("tlm", []))
        manifests = [self.root / "data" / "download-manifest.json"]
        manifests.extend((self.store.root / "projects").glob("*/data/download-manifest.json"))
        for manifest in manifests:
            candidates.extend(_read_json(manifest).get("paths", {}).get("tlm", []))
        return list(dict.fromkeys(str(Path(value).expanduser().resolve())
                                 for value in candidates if isinstance(value, str) and self._valid(value)))

    def _refresh(self, *, force=False):
        current = time.monotonic()
        # Avoid repeatedly reopening large FileGDB catalogs while the UI polls.
        # Still verify that a previously available drive/file has not vanished.
        if not force and current - self.checked_at < 3 and all(self._valid(p) for p in self.paths):
            return
        self.checked_at = current
        self.paths = self._discover()
        if self.paths:
            self.state.update(status="ready", available=True, progress=100,
                              paths=list(self.paths), error=None,
                              message="Dein Landschaftspaket ist bereit.", updated_at=now())
        elif self.state["status"] == "ready":
            self.state.update(status="missing", available=False, progress=0, paths=[],
                              message="Das gespeicherte Landschaftspaket ist nicht mehr erreichbar.", updated_at=now())

    def _set(self, **fields):
        with self.lock:
            self.state.update(fields, updated_at=now())
            _write_json(self.state_file, self.state)

    def status(self) -> dict:
        with self.lock:
            self._refresh()
            return {**self.state, "paths": list(self.paths)}

    def attach(self, project: dict) -> bool:
        """Add shared input to a real project without changing explicit inputs."""
        if project.get("demo"):
            return False
        with self.lock:
            self._refresh()
            if not self.paths:
                return False
            paths = project.setdefault("paths", {})
            if any(self._valid(value) for value in paths.get("tlm", [])):
                return False
            paths["tlm"] = list(self.paths)
            project.update(plan=None, updated_at=now())
            return True

    def start(self) -> dict:
        with self.lock:
            if self.closed:
                raise RuntimeError("GeoCraft wird beendet. Bitte starte das Dashboard erneut.")
            self._refresh(force=True)
            if self.state["available"] or (self.future and not self.future.done()):
                return self.status()
            self.cancelled = threading.Event()
            self._set(status="queued", available=False, progress=0, paths=[], error=None,
                      message="Dein Landschaftspaket wird vorbereitet.")
            self.future = self.pool.submit(self._download)
            return self.status()

    def _download(self):
        try:
            from .catalog import build_download_plan
            from .downloads import DownloadCancelled, download_assets

            if self.cancelled.is_set():
                raise DownloadCancelled("Download pausiert.")
            self._set(status="downloading", progress=1,
                      message="Das Landschaftspaket wird bei swisstopo gesucht.")
            # The catalog selects one national TLM version. This representative
            # Swiss AOI is unrelated to the user's eventual world location.
            plan = build_download_plan([2600000, 1200000, 2600512, 1200512], ["tlm"], 1)
            assets = [asset for asset in plan.get("assets", []) if asset.get("dataset") == "tlm"]
            if not assets:
                raise RuntimeError("swisstopo bietet das Landschaftspaket gerade nicht an. Bitte später erneut versuchen.")
            sizes = [asset.get("size_bytes") for asset in assets]
            self._set(size_bytes=sum(sizes) if all(isinstance(size, int) for size in sizes) else None)

            def progress(percent, message):
                self._set(progress=round(min(99, max(1, float(percent))), 1), message=str(message))

            result = download_assets(assets, self.root / "data", progress, self.cancelled.is_set)
            if self.cancelled.is_set():
                raise DownloadCancelled("Download pausiert.")
            paths = [str(Path(value).resolve()) for value in result.get("paths", {}).get("tlm", [])
                     if self._valid(value)]
            if not paths:
                raise RuntimeError("Das Landschaftspaket enthält keine lesbaren Geodaten. Bitte erneut versuchen.")
            with self.lock:
                _write_json(self.receipt_file, {"paths": paths, "manifest_path": result.get("manifest_path"),
                                               "updated_at": now()})
                self.paths = paths
                self.checked_at = time.monotonic()
                self._set(status="ready", available=True, progress=100, paths=paths, error=None,
                          message="Hurra, dein Landschaftspaket ist bereit!")
        except Exception as exc:
            if self.cancelled.is_set():
                self._set(status="interrupted", available=False,
                          message="Der Download ist pausiert. Bereits geladene Teile bleiben erhalten.", error=None)
            else:
                self._set(status="failed", available=False,
                          message="Das Landschaftspaket konnte gerade nicht geladen werden.", error=str(exc))

    def cancel(self) -> dict:
        with self.lock:
            if self.future and not self.future.done():
                self.cancelled.set()
                self._set(status="cancelling", message="Der Download wird pausiert.")
            return self.status()

    def shutdown(self):
        with self.lock:
            self.closed = True
            self.cancelled.set()
            self.pool.shutdown(wait=False, cancel_futures=True)
