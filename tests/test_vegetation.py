from pathlib import Path
import json

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from geocraft import vegetation as module

BOUNDS = [2630000, 1268000, 2630032, 1268032]


def asset(dataset="vegetation"):
    url = (module.BUCKET + module.PREFIX + "2025/landesforstinventar_vegetationshoehenmodell_stereo_2025_2056.tif"
           if dataset == "vegetation" else "https://data.geo.admin.ch/" + module.FOREST_COLLECTION + "/latest/forest_2056.tif")
    return {"url": url, "dataset": dataset, "bbox_lv95": BOUNDS, "resolution_m": 2,
            "reference_year": 2025, "provider": "WSL", "license_url": module.LICENSE_URL}


class Probe:
    is_redirect = False
    def __init__(self, code=206):
        self.status_code = code
        self.headers = {"Content-Range": "bytes 0-15/61938576817"}
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass


def local_source(tmp_path, data, nodata=-9999, crs="EPSG:2056"):
    path = tmp_path / "source.tif"
    with rasterio.open(path, "w", driver="GTiff", width=32, height=32, count=1, dtype="float32",
                       crs=crs, transform=from_origin(BOUNDS[0], BOUNDS[3], 1, 1), nodata=nodata) as ds:
        ds.write(data.astype("float32"), 1)
    return path


def test_latest_national_mosaic_discovery_preserves_year_and_separate_global_size(monkeypatch):
    record = {"success": True, "result": {"license_title": "ODbL / DbCL", "license_url": module.LICENSE_URL,
        "resources": [{"name": "2024 mosaic (2017–2024)", "url": "https://envicloud.wsl.ch/#/?bucket=" + module.BUCKET + "&prefix=" + module.PREFIX + "2024"},
                      {"name": "2025 mosaic (2018–2025)", "url": "https://envicloud.wsl.ch/#/?bucket=" + module.BUCKET + "&prefix=" + module.PREFIX + "2025"}]}}
    listing = ('<ListBucketResult><Contents><Key>' + module.PREFIX + '2025/landesforstinventar_vegetationshoehenmodell_stereo_2025_2056.tif</Key><Size>61938576817</Size></Contents></ListBucketResult>').encode()
    monkeypatch.setattr(module, "_bounded_get", lambda url, **kwargs: json.dumps(record).encode() if url == module.ENVIdAT_API else listing)
    result = module.discover_vegetation_asset(BOUNDS, 2)
    assert result["reference_year"] == 2025 and result["acquisition_year"] is None
    assert result["size_bytes"] is None and result["source_size_bytes"] == 61938576817
    assert result["height_reference"] == "above_ground" and result["resolution"] == 2


def test_no_full_download_when_http_ranges_are_not_supported(monkeypatch, tmp_path):
    monkeypatch.setattr(module.requests, "get", lambda *args, **kwargs: Probe(200))
    with pytest.raises(ValueError, match="Bereichsabrufe"):
        module.download_vegetation_window(asset(), tmp_path / "result.tif")
    assert not (tmp_path / "result.tif").exists()


def test_bounded_height_crop_nodata_zero_and_verified_cache_reuse(monkeypatch, tmp_path):
    data = np.zeros((32, 32), dtype="float32")
    data[4:12, 4:12] = 21
    data[16:, 16:] = -9999
    source = local_source(tmp_path, data)
    original_open = rasterio.open
    monkeypatch.setattr(rasterio, "open", lambda path, *args, **kwargs: original_open(source if str(path).startswith("/vsicurl/") else path, *args, **kwargs))
    calls = []
    monkeypatch.setattr(module.requests, "get", lambda *args, **kwargs: calls.append(args) or Probe())
    destination = tmp_path / "crop.tif"
    result = module.download_vegetation_window(asset(), destination)
    with original_open(destination) as ds:
        grid = ds.read(1, masked=True)
        assert ds.shape == (16, 16) and ds.crs.to_epsg() == 2056
        assert float(grid.min()) == 0 and float(grid.max()) == 21 and grid.count() == 192
    assert result["receipt"]["valid_fraction"] == .75
    assert result["receipt"]["usable_paths"] == [str(destination)]
    repeated = module.download_vegetation_window(asset(), destination)
    assert repeated["reused"] and len(calls) == 1
    changed = asset(); changed["resolution_m"] = 4
    assert module._cached_window(changed, destination) is None


def test_forest_probability_is_not_dtm_subtracted_and_nodata_is_not_conifer(monkeypatch, tmp_path):
    data = np.zeros((32, 32), dtype="float32"); data[:16] = 84; data[16:, 16:] = -128
    source = local_source(tmp_path, data, nodata=-128)
    original_open = rasterio.open
    monkeypatch.setattr(rasterio, "open", lambda path, *args, **kwargs: original_open(source if str(path).startswith("/vsicurl/") else path, *args, **kwargs))
    monkeypatch.setattr(module.requests, "get", lambda *args, **kwargs: Probe())
    result = module.download_forest_mix_window(asset("forest_mix"), tmp_path / "mix.tif")
    with original_open(result["path"]) as ds:
        grid = ds.read(1, masked=True)
        assert grid.count() == 192 and float(grid.min()) == 0 and float(grid.max()) == 84
        assert ds.tags()["units"] == "percent"
    assert result["receipt"]["height_reference"] == "not_applicable"


def test_window_bounds_host_and_cancellation_enforced_before_remote_io(tmp_path):
    with pytest.raises(ValueError, match="1024"):
        module._grid([2630000, 1268000, 2639000, 1277000], 2)
    wrong = asset(); wrong["url"] = "https://example.org/a_2056.tif"
    with pytest.raises(ValueError, match="verifizierte"):
        module.download_vegetation_window(wrong, tmp_path / "bad.tif")
    with pytest.raises(InterruptedError):
        module.download_vegetation_window(asset(), tmp_path / "cancel.tif", cancelled=lambda: True)
