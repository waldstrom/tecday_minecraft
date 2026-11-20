"""Small durable SQLite catalog. All output files stay outside the catalog."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, root: Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root / "geocraft.sqlite"
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            conn.execute("CREATE INDEX IF NOT EXISTS jobs_by_project ON jobs(json_extract(payload, '$.project_id'))")
            conn.execute("CREATE INDEX IF NOT EXISTS jobs_by_status ON jobs(json_extract(payload, '$.status'))")
        # Only unfinished jobs need recovery, including those from an older version.
        for job in self.latest_jobs(active_only=True, limit=-1):
            job.update(status="interrupted", finished_at=now(),
                       message="Der vorherige Dienst wurde beendet. Auftrag erneut starten.")
            self.put("jobs", job)
        # Existing 1.0 projects keep their established semantic appearance.
        # New projects use the imagery defaults from ProjectSettings.
        from .models import PATH_CATEGORIES
        for project in self.list("projects"):
            before = json.dumps(project, sort_keys=True)
            project.setdefault("color_mode", "semantic")
            project.setdefault("relief_mode", "auto")
            project.setdefault("material_palette", "balanced")
            project.setdefault("color_roofs", False)
            project.setdefault("orthophoto_year", None)
            project.setdefault("export_formats", ["bedrock", "java"])
            project.setdefault("semantic_sources", [])
            if not project.get("osm_option_initialized"):
                selections = project["semantic_sources"]
                if selections and "osm_waterways" not in selections:
                    selections.append("osm_waterways")
                    project["semantic_data"] = {}
                project["osm_option_initialized"] = True
            plan = project.get("plan") or {}
            if "buildings" in plan.get("local_sources", {}) and not plan.get("building_coverage_checked"):
                project["plan"] = None
            paths = project.setdefault("paths", {})
            for category in PATH_CATEGORIES:
                paths.setdefault(category, [])
            if json.dumps(project, sort_keys=True) != before:
                self.put("projects", project)

    def connect(self):
        conn = sqlite3.connect(self.db, timeout=30)
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @staticmethod
    def _table(table: str) -> str:
        if table not in ("projects", "jobs"):
            raise ValueError("Invalid catalog table")
        return table

    def put(self, table: str, payload: dict) -> dict:
        table = self._table(table)
        with self.connect() as conn:
            conn.execute(
                f"INSERT INTO {table}(id,payload) VALUES (?,?) "
                "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                (payload["id"], json.dumps(payload, ensure_ascii=False, allow_nan=False)),
            )
        return payload

    def get(self, table: str, item_id: str) -> dict | None:
        table = self._table(table)
        with self.connect() as conn:
            row = conn.execute(f"SELECT payload FROM {table} WHERE id=?", (item_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self, table: str) -> list[dict]:
        table = self._table(table)
        with self.connect() as conn:
            rows = conn.execute(f"SELECT payload FROM {table} ORDER BY rowid DESC").fetchall()
        return [json.loads(row[0]) for row in rows]

    def latest_jobs(self, *, project_id=None, active_only=False, limit=100):
        clauses, params = [], []
        if project_id:
            clauses.append("json_extract(payload, '$.project_id') = ?")
            params.append(project_id)
        if active_only:
            clauses.append("json_extract(payload, '$.status') IN ('queued','running','cancelling')")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connect() as conn:
            rows = conn.execute("SELECT payload FROM jobs" + where + " ORDER BY rowid DESC LIMIT ?",
                                (*params, limit)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def project_choices(self):
        with self.connect() as conn:
            rows = conn.execute("SELECT id, json_extract(payload,'$.name'), json_extract(payload,'$.demo') "
                                "FROM projects ORDER BY rowid DESC").fetchall()
        return [dict(id=key, name=name, demo=bool(demo)) for key, name, demo in rows]

    def create_project(self, settings: dict) -> dict:
        from .models import PATH_CATEGORIES
        value = dict(settings, osm_option_initialized=True, id=uuid4().hex, created_at=now(), updated_at=now(),
                     paths={k: [] for k in PATH_CATEGORIES}, plan=None, result=None)
        self.project_dir(value["id"]).mkdir(parents=True)
        return self.put("projects", value)

    def project_dir(self, project_id: str) -> Path:
        # IDs never come from a user-controlled pathname.
        if len(project_id) != 32 or any(c not in "0123456789abcdef" for c in project_id):
            raise ValueError("Ungültige Projekt-ID.")
        return self.root / "projects" / project_id
