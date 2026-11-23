"""Resumable, verified, cancellable downloads and bounded ZIP extraction."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.parse import urlparse

import requests

from .catalog import CatalogError, _request, validate_official_url

CHUNK = 1024 * 1024
MAX_ARCHIVE_FILES = 200_000
MAX_UNPACKED_BYTES = 150 * 1024 ** 3
PATH_KEYS = ("dem", "orthophoto", "surface", "bathymetry", "vegetation", "forest_mix", "habitat", "buildings", "tlm", "landcover",
             "roads", "railways", "water", "trees", "structures")


class DownloadCancelled(RuntimeError):
    pass


def _check_cancel(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise DownloadCancelled("Download abgebrochen. Teil-Dateien bleiben für die Fortsetzung erhalten.")


def _atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def _hash_file(path: Path, cancelled=lambda: False) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            _check_cancel(cancelled)
            sha.update(chunk)
    return sha.hexdigest()


def _safe_filename(asset: dict) -> str:
    # The ID is derived from the actual URL rather than accepting a client path.
    url = validate_official_url(str(asset["url"]))
    source = PurePosixPath(urlparse(url).path).name
    name = re.sub(r"[^A-Za-z0-9._-]", "_", source).strip(". ")[:180]
    if not name:
        raise CatalogError("Download-Adresse enthält keinen Dateinamen.")
    return hashlib.sha256(url.encode()).hexdigest()[:12] + "_" + name


def _get_int(value) -> int | None:
    try:
        number = int(value)
        return number if number >= 0 else None
    except (ValueError, TypeError):
        return None


def _budget_error(kind):
    return CatalogError(f"Browser-Speicherlimit für {kind} überschritten. Bitte einen kleineren Ausschnitt "
                        "wählen oder lokale Geodateien beziehungsweise einen bereits entpackten FileGDB-Ordner zuweisen.")


def _download_one(asset: dict, directory: Path, progress, cancelled, *, max_bytes=None) -> tuple[Path, dict]:
    expected = _get_int(asset.get("size_bytes"))
    if max_bytes is not None and expected is not None and expected > max_bytes:
        raise _budget_error("Downloads")
    directory.mkdir(parents=True, exist_ok=True)
    url = validate_official_url(str(asset["url"]))
    target = directory / _safe_filename(asset)
    partial = target.with_name(target.name + ".part")
    state_path = target.with_name(target.name + ".part.json")
    receipt_path = target.with_name(target.name + ".asset.json")
    expected_hash = asset.get("checksum_sha256")
    if expected_hash and not re.fullmatch(r"[0-9a-fA-F]{64}", str(expected_hash)):
        raise CatalogError("Ungültige SHA256-Prüfsumme im Downloadplan.")
    expected_hash = str(expected_hash).lower() if expected_hash else None
    if target.exists():
        if max_bytes is not None and target.stat().st_size > max_bytes:
            raise _budget_error("Downloads")
        previous = {}
        if receipt_path.exists():
            try:
                previous = json.loads(receipt_path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                pass
        wanted_hash = expected_hash or previous.get("sha256")
        size_ok = expected is None or target.stat().st_size == expected
        if wanted_hash and size_ok and _hash_file(target, cancelled) == wanted_hash:
            progress(1.0, f"Bereits geprüft: {asset.get('filename', target.name)}")
            receipt = {**asset, "local_path": str(target.resolve()), "sha256": wanted_hash,
                       "downloaded_bytes": target.stat().st_size, "cached": True,
                       "verified_at": datetime.now(timezone.utc).isoformat()}
            _atomic_json(receipt_path, receipt)
            return target, receipt
    # A saved partial can only be reused for exactly the same source/version.
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    previous_etag = state.get("etag")
    if partial.exists() and (state.get("url") != url or state.get("checksum_sha256") != expected_hash
            or (asset.get("etag") and previous_etag and asset["etag"] != previous_etag)
            or (not expected_hash and not previous_etag)):
        partial.unlink()
    _atomic_json(state_path, {"url": url, "checksum_sha256": expected_hash,
                             "etag": asset.get("etag") or previous_etag})
    last_error = None
    for attempt in range(4):
        _check_cancel(cancelled)
        offset = partial.stat().st_size if partial.exists() else 0
        if max_bytes is not None and offset > max_bytes:
            raise _budget_error("Downloads")
        if expected is not None and offset > expected:
            partial.unlink()
            offset = 0
        # A cancelled process may have received all bytes but not finalized yet.
        if expected is not None and offset == expected and expected_hash:
            digest = _hash_file(partial, cancelled)
            if digest == expected_hash:
                os.replace(partial, target)
                state_path.unlink(missing_ok=True)
                receipt = {**asset, "local_path": str(target.resolve()), "sha256": digest,
                           "downloaded_bytes": expected, "cached": False,
                           "verified_at": datetime.now(timezone.utc).isoformat()}
                _atomic_json(receipt_path, receipt)
                progress(1.0, f"Geprüft: {asset.get('filename', target.name)}")
                return target, receipt
            partial.unlink()
            offset = 0
        headers = {}
        if offset:
            headers["Range"] = f"bytes={offset}-"
            if previous_etag or asset.get("etag"):
                headers["If-Range"] = previous_etag or asset["etag"]
        sha = hashlib.sha256()
        try:
            with _request("GET", url, headers=headers, stream=True,
                          check_cancel=lambda: _check_cancel(cancelled)) as response:
                response_etag = response.headers.get("ETag")
                if response_etag:
                    previous_etag = response_etag
                    _atomic_json(state_path, {"url": url, "checksum_sha256": expected_hash,
                                             "etag": response_etag})
                total = expected
                if offset and response.status_code == 206:
                    match = re.match(r"bytes (\d+)-(\d+)/(\d+|\*)", response.headers.get("Content-Range", ""))
                    if not match or int(match.group(1)) != offset:
                        raise CatalogError("Der Server lieferte einen unpassenden Teilbereich; Download nicht übernommen.")
                    server_total = int(match.group(3)) if match.group(3) != "*" else None
                    if expected is not None and server_total not in (None, expected):
                        raise CatalogError("Die Dateigröße hat sich seit der Planung geändert. Bitte neu planen.")
                    total = total if total is not None else server_total
                    with partial.open("rb") as existing:
                        while chunk := existing.read(CHUNK):
                            _check_cancel(cancelled)
                            sha.update(chunk)
                    mode = "ab"
                else:
                    offset = 0
                    mode = "wb"
                    length = _get_int(response.headers.get("Content-Length"))
                    if expected is not None and length not in (None, expected):
                        raise CatalogError("Die Dateigröße hat sich seit der Planung geändert. Bitte neu planen.")
                    total = total if total is not None else length
                if max_bytes is not None and total is not None and total > max_bytes:
                    raise _budget_error("Downloads")
                current = offset
                last_report = 0.0
                with partial.open(mode) as f:
                    for chunk in response.iter_content(chunk_size=CHUNK):
                        _check_cancel(cancelled)
                        if not chunk:
                            continue
                        # Check before retaining this chunk in the filesystem.
                        # HTTP transports may separately buffer response data.
                        if max_bytes is not None and current + len(chunk) > max_bytes:
                            raise _budget_error("Downloads")
                        f.write(chunk)
                        sha.update(chunk)
                        current += len(chunk)
                        if total is not None and current > total:
                            raise CatalogError("Der Download ist größer als angekündigt; Datei bleibt ungeprüft.")
                        now = time.monotonic()
                        if now - last_report >= 1.5:
                            ratio = min(0.99, current / total) if total else 0.0
                            suffix = f" / {total / 1024**2:.1f} MiB" if total else " (Gesamtgröße unbekannt)"
                            progress(ratio, f"{asset.get('filename', target.name)}: {current / 1024**2:.1f} MiB{suffix}")
                            last_report = now
                    f.flush()
                    os.fsync(f.fileno())
                if total is not None and current != total:
                    raise requests.ConnectionError(f"Unvollständiger Download: {current} von {total} Bytes")
                digest = sha.hexdigest()
                if expected_hash and digest != expected_hash:
                    partial.unlink(missing_ok=True)
                    raise CatalogError("SHA256-Prüfung fehlgeschlagen. Die Datei wurde nicht als vollständig gespeichert.")
                _check_cancel(cancelled)
                os.replace(partial, target)
                state_path.unlink(missing_ok=True)
                receipt = {**asset, "local_path": str(target.resolve()), "sha256": digest,
                           "downloaded_bytes": current, "cached": False,
                           "verified_at": datetime.now(timezone.utc).isoformat(),
                           "provider_checksum_verified": bool(expected_hash)}
                _atomic_json(receipt_path, receipt)
                progress(1.0, f"Geprüft: {asset.get('filename', target.name)}")
                return target, receipt
        except (requests.ConnectionError, requests.Timeout,
                requests.exceptions.ChunkedEncodingError) as exc:
            last_error = exc
            if attempt < 3:
                progress(0.0, "Verbindung unterbrochen; der Download wird fortgesetzt …")
                for _ in range(2 ** attempt * 4):
                    _check_cancel(cancelled)
                    time.sleep(0.25)
    raise CatalogError(f"Download nach mehreren Versuchen unterbrochen: {last_error}")


def safe_extract_zip(archive: Path, destination: Path, *, cancelled=lambda: False,
                     max_unpacked_bytes: int = MAX_UNPACKED_BYTES,
                     max_files: int = MAX_ARCHIVE_FILES) -> list[Path]:
    """Extract into a new tree, rejecting traversal, links, and Windows devices.

    Only the fully extracted directory is promoted. A failed/cancelled extraction
    can be safely repeated while preserving the verified original archive.
    """
    destination = Path(destination)
    marker = destination / ".geocraft-extracted.json"
    if marker.exists():
        try:
            record = json.loads(marker.read_text(encoding="utf-8"))
            if record.get("archive_size") == archive.stat().st_size and record.get("archive_mtime_ns") == archive.stat().st_mtime_ns:
                paths = [destination / v for v in record.get("members", [])]
                if all(p.exists() for p in paths):
                    return paths
        except (ValueError, OSError):
            pass
    staging = destination.with_name(destination.name + ".extracting")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)
    members = []
    try:
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
            if len(infos) > max_files:
                raise CatalogError("Das ZIP enthält zu viele Dateien.")
            total = sum(z.file_size for z in infos)
            if total > max_unpacked_bytes:
                raise CatalogError("Das entpackte ZIP überschreitet die erlaubte Größe.")
            available = shutil.disk_usage(staging).free
            if total > available - 100 * 1024 ** 2:
                raise CatalogError(f"Nicht genügend freier Speicher zum Entpacken ({total / 1024**3:.1f} GiB benötigt).")
            planned = []
            names = set()
            for info in infos:
                name = info.filename.replace("\\", "/")
                parts = PurePosixPath(name).parts
                if (not parts or name.startswith("/") or ".." in parts
                        or any(":" in p or p.endswith((" ", ".")) for p in parts)
                        or any(re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", p, re.I) for p in parts)
                        or stat.S_ISLNK(info.external_attr >> 16)):
                    raise CatalogError("Das ZIP enthält einen unsicheren Dateipfad oder einen Link.")
                lower = "/".join(parts).lower()
                if lower in names:
                    raise CatalogError("Das ZIP enthält doppelte Dateinamen.")
                names.add(lower)
                path = staging.joinpath(*parts)
                planned.append((info, path))
            for info, path in planned:
                _check_cancel(cancelled)
                if info.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as source, path.open("wb") as sink:
                    copied = 0
                    while chunk := source.read(CHUNK):
                        _check_cancel(cancelled)
                        copied += len(chunk)
                        if copied > info.file_size:
                            raise CatalogError("ZIP-Inhalt überschreitet die angekündigte Dateigröße.")
                        sink.write(chunk)
                members.append(path.relative_to(staging).as_posix())
        _atomic_json(staging / ".geocraft-extracted.json", {
            "archive_size": archive.stat().st_size,
            "archive_mtime_ns": archive.stat().st_mtime_ns,
            "members": members})
        if destination.exists():
            shutil.rmtree(destination)
        os.replace(staging, destination)
        return [destination / name for name in members]
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def classify_paths(paths: list[Path], dataset: str | None = None) -> dict[str, list[str]]:
    """Identify usable datasets, including whole FileGDB directory roots."""
    result: dict[str, list[str]] = {key: [] for key in PATH_KEYS}
    candidates: set[Path] = set()
    for path in map(Path, paths):
        # Internal FileGDB files are never passed individually to GDAL.
        gdb = next((p for p in [path, *path.parents] if p.suffix.lower() == ".gdb"), None)
        if gdb:
            candidates.add(gdb)
        elif path.suffix.lower() in (".tif", ".tiff", ".asc", ".ascii", ".gpkg", ".shp", ".geojson", ".dxf", ".gml", ".cityjson", ".json"):
            if not path.name.startswith("."):
                candidates.add(path)
    for path in sorted(candidates):
        name = path.name.lower()
        suffix = path.suffix.lower()
        if suffix in (".tif", ".tiff", ".asc", ".ascii"):
            # RGB imagery and surface heights must never become ground elevation.
            if dataset in ("dem", "orthophoto", "surface", "bathymetry", "vegetation", "forest_mix", "habitat"):
                keys = [dataset]
            elif "swissimage" in name or "orthophoto" in name:
                keys = ["orthophoto"]
            elif "swisssurface3d" in name:
                keys = ["surface"]
            elif "swissbathy" in name:
                keys = ["bathymetry"]
            elif any(v in name for v in ("chm", "vegetation", "vegetationshoehe")):
                keys = ["vegetation"]
            else:
                keys = ["dem"]
        elif dataset == "buildings" or "swissbuildings" in name or suffix in (".dxf", ".gml", ".cityjson"):
            keys = ["buildings"]
        elif suffix in (".gpkg", ".gdb"):
            # Multi-layer containers are filtered by the processing layer reader.
            keys = ["landcover", "roads", "railways", "water", "trees", "structures"]
            if dataset != "tlm":
                keys.append("buildings")
            else:
                keys.append("tlm")
        elif "bodenbedeckung" in name:
            keys = ["landcover"]
        elif "strasse" in name or "road" in name:
            keys = ["roads"]
        elif "eisenbahn" in name or "rail" in name:
            keys = ["railways"]
        elif any(v in name for v in ("fliessgewaesser", "gewaesser", "water")):
            keys = ["water"]
        elif any(v in name for v in ("einzelbaum", "gebuesch", "tree")):
            keys = ["trees"]
        elif any(v in name for v in ("staubaute", "sportbaute", "verkehrsbaute")):
            keys = ["structures"]
        elif "gebaeude" in name or "building" in name:
            keys = ["buildings"]
        else:
            continue
        for key in keys:
            absolute = str(path.resolve())
            if absolute not in result[key]:
                result[key].append(absolute)
    return result


def download_assets(assets: list[dict], destination: Path, progress=lambda p, m: None,
                    cancelled=lambda: False, *, max_download_bytes=None,
                    max_unpacked_bytes=None, max_archive_files=None) -> dict:
    """Download only assets explicitly selected by the caller.

    National TLM assets are never implicitly added here. The UI must display
    their scope and size and ask for an explicit selection before calling.
    Progress uses a 0..100 scale, with per-file byte details in messages.
    Optional budgets apply cumulatively to this call. Native callers keep their
    existing limits; the browser passes bounded download and ZIP allowances.
    """
    if not assets:
        raise CatalogError("Es wurden keine Dateien zum Download ausgewählt.")
    if len(assets) > 256:
        raise CatalogError("Höchstens 256 Dateien pro Downloadauftrag sind erlaubt.")
    for budget in (max_download_bytes, max_unpacked_bytes, max_archive_files):
        if budget is not None and (not isinstance(budget, int) or isinstance(budget, bool) or budget < 0):
            raise ValueError("Download-Budgets müssen nichtnegative ganze Zahlen sein.")
    if max_download_bytes is not None:
        known_bytes = sum(_get_int(asset.get("size_bytes")) or 0 for asset in assets
                          if asset.get("download_mode") not in ("cog_window", "feature_window"))
        if known_bytes > max_download_bytes:
            raise _budget_error("Downloads")
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    paths: dict[str, list[str]] = {key: [] for key in PATH_KEYS}
    # A later imagery-only download must retain receipts for existing terrain
    # and building files, including their licensing and acquisition metadata.
    manifest_path = destination / "download-manifest.json"
    previous_files = []
    manifest_paths = {key: [] for key in PATH_KEYS}
    if manifest_path.exists():
        try:
            previous = json.loads(manifest_path.read_text(encoding="utf-8"))
            previous_files = previous.get("files", [])
            for key in PATH_KEYS:
                manifest_paths[key] = list(previous.get("paths", {}).get(key, []))
        except (OSError, ValueError, AttributeError):
            pass
    files = [f for f in previous_files if isinstance(f, dict) and f.get("url")]
    warnings = []
    count = len(assets)
    downloaded_bytes = unpacked_bytes = archive_files = 0
    for index, asset in enumerate(assets):
        _check_cancel(cancelled)
        dataset = asset.get("dataset")
        if dataset not in ("dem", "orthophoto", "buildings", "tlm", "surface", "bathymetry", "vegetation", "forest_mix", "habitat"):
            raise CatalogError("Unbekannter Datensatz im Downloadauftrag.")
        directory = destination / dataset
        size = _get_int(asset.get("size_bytes"))
        if size and shutil.disk_usage(destination).free < size + 100 * 1024 ** 2:
            raise CatalogError("Nicht genügend freier Speicher für die ausgewählte Datei.")
        def file_progress(fraction, message):
            progress(100 * (index + fraction * 0.9) / count, message)
        if asset.get("download_mode") in ("cog_window", "feature_window"):
            if dataset not in ("vegetation", "forest_mix", "habitat"):
                raise CatalogError("Unzulässiger Ausschnitt-Download.")
            from .vegetation import download_vegetation_window, download_forest_mix_window
            if dataset == "habitat":
                from .habitat import download_habitat_window
                reader = download_habitat_window
            else:
                reader = download_vegetation_window if dataset == "vegetation" else download_forest_mix_window
            window_key = hashlib.sha256(json.dumps({"url": asset["url"],
                "bbox": asset["bbox_lv95"], "resolution": asset["resolution"]}, sort_keys=True).encode()).hexdigest()[:16]
            directory.mkdir(parents=True, exist_ok=True)
            try:
                window_result = reader(asset, directory / f"{dataset}-{window_key}.tif",
                    progress=lambda p, m: file_progress(float(p) / 100, m), cancelled=cancelled)
            except (InterruptedError, DownloadCancelled):
                raise
            except Exception as exc:
                message = f"Optionale Quelle {dataset} konnte nicht geladen werden: {exc}"
                warnings.append(message)
                progress(100 * (index + 1) / count, message)
                _atomic_json(manifest_path, {"files": files, "paths": manifest_paths,
                    "warnings": warnings, "updated_at": datetime.now(timezone.utc).isoformat()})
                continue
            archive, receipt = Path(window_result["path"]), window_result["receipt"]
            warnings.extend(receipt.get("warnings", []))
        else:
            options = {} if max_download_bytes is None else {"max_bytes": max_download_bytes - downloaded_bytes}
            archive, receipt = _download_one(asset, directory, file_progress, cancelled, **options)
        if max_download_bytes is not None:
            downloaded_bytes += archive.stat().st_size
            if downloaded_bytes > max_download_bytes:
                raise _budget_error("Downloads")
        if archive.suffix.lower() == ".zip":
            progress(100 * (index + 0.92) / count, f"Entpacke {asset.get('filename', archive.name)} …")
            # Keep the extraction root short for ordinary Windows installations.
            # The provider's nested FileGDB name is preserved inside this folder.
            extraction_key = hashlib.sha256(str(asset["url"]).encode()).hexdigest()[:16]
            extraction_options = {}
            if max_unpacked_bytes is not None or max_archive_files is not None:
                with zipfile.ZipFile(archive) as package:
                    infos = package.infolist()
                    size, entries = sum(info.file_size for info in infos), len(infos)
                if max_unpacked_bytes is not None:
                    remaining = max_unpacked_bytes - unpacked_bytes
                    if size > remaining:
                        raise _budget_error("entpackte ZIP-Dateien")
                    extraction_options["max_unpacked_bytes"] = remaining
                if max_archive_files is not None:
                    remaining_files = max_archive_files - archive_files
                    if entries > remaining_files:
                        raise _budget_error("ZIP-Einträge")
                    extraction_options["max_files"] = remaining_files
                unpacked_bytes += size
                archive_files += entries
            members = safe_extract_zip(archive, directory / ("extracted-" + extraction_key),
                                       cancelled=cancelled, **extraction_options)
        else:
            members = [archive]
        classified = classify_paths(members, dataset)
        if not any(classified.values()):
            warnings.append(f"{asset.get('filename', archive.name)} enthält keine unterstützte Eingabedatei.")
        for key, values in classified.items():
            for value in values:
                if value not in paths[key]:
                    paths[key].append(value)
                if value not in manifest_paths[key]:
                    manifest_paths[key].append(value)
        receipt["usable_paths"] = classified
        files = [f for f in files if (f.get("url"), f.get("extracted_bbox_lv95")) !=
                 (receipt["url"], receipt.get("extracted_bbox_lv95"))]
        files.append(receipt)
        # Persist after every completed file; an interrupted run remains auditable.
        _atomic_json(destination / "download-manifest.json", {"files": files, "paths": manifest_paths,
            "warnings": warnings, "updated_at": datetime.now(timezone.utc).isoformat()})
        progress(100 * (index + 1) / count, f"{index + 1}/{count} Dateien bereit")
    return {"paths": paths, "files": files, "warnings": warnings,
            "manifest_path": str((destination / "download-manifest.json").resolve())}
