"""Keep browser downloads bounded without changing desktop download defaults."""
import hashlib
import io
import json
from pathlib import Path
import zipfile

import pytest

from geocraft import browser_run, downloads, workflow
from geocraft.catalog import CatalogError


class Stream:
    def __init__(self, chunks, headers=None):
        self.chunks = chunks
        self.headers = {} if headers is None else headers
        self.status_code = 200
        self.read_count = 0
        self.closed = False
    def __enter__(self):
        return self
    def __exit__(self, *args):
        self.closed = True
    def iter_content(self, chunk_size):
        for chunk in self.chunks:
            self.read_count += 1
            yield chunk


def asset(name, body, *, known=True, dataset="dem"):
    result = {"id": name, "dataset": dataset, "filename": name,
              "url": "https://data.geo.admin.ch/" + name,
              "checksum_sha256": hashlib.sha256(body).hexdigest()}
    if known:
        result["size_bytes"] = len(body)
    return result


def zip_bytes(name, body):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr(name, body)
    return buffer.getvalue()


def test_known_cumulative_download_size_is_rejected_before_network(tmp_path, monkeypatch):
    items = [asset("a.tif", b"1234"), asset("b.tif", b"5678")]
    monkeypatch.setattr(downloads, "_request", lambda *a, **k: pytest.fail("Oversized plan reached the network"))
    with pytest.raises(CatalogError, match="Browser-Speicherlimit.*Downloads"):
        downloads.download_assets(items, tmp_path / "data", max_download_bytes=6)
    assert not (tmp_path / "data").exists()


def test_single_known_oversize_is_rejected_before_network(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "_request", lambda *a, **k: pytest.fail("Oversized file reached the network"))
    with pytest.raises(CatalogError, match="Browser-Speicherlimit"):
        downloads._download_one(asset("a.tif", b"12345678"), tmp_path / "data", lambda *a: None,
                                lambda: False, max_bytes=6)
    assert not (tmp_path / "data").exists()


def test_unknown_length_stops_at_first_excess_chunk_without_retaining_it(tmp_path, monkeypatch):
    stream = Stream([b"1234", b"5678", b"never read"])
    item = asset("a.tif", b"12345678never read", known=False)
    monkeypatch.setattr(downloads, "_request", lambda *a, **k: stream)
    with pytest.raises(CatalogError, match="Browser-Speicherlimit"):
        downloads.download_assets([item], tmp_path, max_download_bytes=6)
    assert stream.closed and stream.read_count == 2
    partial = next((tmp_path / "dem").glob("*.part"))
    assert partial.read_bytes() == b"1234"
    assert not (tmp_path / "dem" / downloads._safe_filename(item)).exists()


def test_content_length_limit_rejects_before_reading_body(tmp_path, monkeypatch):
    stream = Stream([b"12345678"], {"Content-Length": "8"})
    monkeypatch.setattr(downloads, "_request", lambda *a, **k: stream)
    with pytest.raises(CatalogError, match="Browser-Speicherlimit"):
        downloads.download_assets([asset("a.tif", b"12345678", known=False)], tmp_path, max_download_bytes=6)
    assert stream.closed and stream.read_count == 0


def test_unknown_size_downloads_share_one_budget(tmp_path, monkeypatch):
    streams = [Stream([b"1234"]), Stream([b"5678"])]
    queue = iter(streams)
    monkeypatch.setattr(downloads, "_request", lambda *a, **k: next(queue))
    items = [asset("a.tif", b"1234", known=False), asset("b.tif", b"5678", known=False)]
    with pytest.raises(CatalogError, match="Browser-Speicherlimit"):
        downloads.download_assets(items, tmp_path, max_download_bytes=6)
    assert (tmp_path / "dem" / downloads._safe_filename(items[0])).read_bytes() == b"1234"
    assert all(stream.closed for stream in streams)
    assert next((tmp_path / "dem").glob("*.part")).stat().st_size == 0


@pytest.mark.parametrize("quota", ["bytes", "entries"])
def test_extraction_budget_is_cumulative_across_online_archives(tmp_path, monkeypatch, quota):
    bodies = [zip_bytes("a.tif", b"1234"), zip_bytes("b.tif", b"5678")]
    queue = iter(Stream([body]) for body in bodies)
    monkeypatch.setattr(downloads, "_request", lambda *a, **k: next(queue))
    items = [asset(f"{index}.zip", body) for index, body in enumerate(bodies)]
    kwargs = {"max_download_bytes": sum(map(len, bodies)),
              "max_unpacked_bytes": 6 if quota == "bytes" else 100,
              "max_archive_files": 1 if quota == "entries" else 100}
    with pytest.raises(CatalogError, match="Browser-Speicherlimit"):
        downloads.download_assets(items, tmp_path, **kwargs)
    extracted = list((tmp_path / "dem").glob("extracted-*"))
    assert len(extracted) == 1
    assert (extracted[0] / "a.tif").read_bytes() == b"1234"
    assert not list(tmp_path.rglob("*.extracting"))


def test_desktop_default_still_downloads_and_extracts_all_files(tmp_path, monkeypatch):
    bodies = [zip_bytes("a.tif", b"1234"), zip_bytes("b.tif", b"5678")]
    queue = iter(Stream([body]) for body in bodies)
    monkeypatch.setattr(downloads, "_request", lambda *a, **k: next(queue))
    result = downloads.download_assets([asset(f"{i}.zip", b) for i, b in enumerate(bodies)], tmp_path)
    assert [Path(p).read_bytes() for p in result["paths"]["dem"]] == [b"1234", b"5678"]


def test_cached_download_does_not_bypass_budget(tmp_path, monkeypatch):
    item = asset("a.tif", b"12345678", known=False)
    monkeypatch.setattr(downloads, "_request", lambda *a, **k: Stream([b"12345678"]))
    downloads.download_assets([item], tmp_path)
    monkeypatch.setattr(downloads, "_request", lambda *a, **k: pytest.fail("Cached file should be rejected before network"))
    with pytest.raises(CatalogError, match="Browser-Speicherlimit"):
        downloads.download_assets([item], tmp_path, max_download_bytes=6)


def test_browser_online_extraction_uses_remaining_local_zip_budget(tmp_path, monkeypatch):
    local = tmp_path / "local.zip"
    local.write_bytes(zip_bytes("terrain.tif", b"1234"))
    remote = zip_bytes("building.gpkg", b"5678")
    item = asset("building.zip", remote, dataset="buildings")
    monkeypatch.setattr(browser_run, "MAX_LOCAL_ZIP_BYTES", 6)
    monkeypatch.setattr(workflow, "workflow_assets", lambda *a, **k: ({}, [item]))
    monkeypatch.setattr(workflow, "prepare_semantic_sources", lambda *a, **k: {})
    monkeypatch.setattr(downloads, "_request", lambda *a, **k: Stream([remote]))
    monkeypatch.setattr(browser_run, "process_project", lambda *a, **k: pytest.fail("Over-budget input reached processing"))
    with pytest.raises(CatalogError, match="Browser-Speicherlimit.*entpackte ZIP"):
        browser_run.run(json.dumps({"source": "online", "project": {
            "bbox_lv95": [2630000, 1268000, 2630032, 1268032], "resolution": 1,
            "datasets": ["dem", "buildings"], "semantic_sources": []},
            "paths": {"dem": [str(local)]}}), lambda *a: None, work_dir=tmp_path / "work")
    assert (tmp_path / "work/data/dem-0/terrain.tif").is_file()
    assert not list((tmp_path / "work/data/buildings").glob("extracted-*"))
