"""Compare the bounded WASM TIFF bridge to native GDAL's real codecs."""
import itertools
from types import SimpleNamespace
import zlib

import numpy as np
import pytest
import rasterio
from rasterio.transform import Affine, from_origin

from geocraft import browser_cog, browser_raster, orthophoto, processing


TRANSFORM = from_origin(2600000, 1200256, 1, 1)


def write_tiff(path, pixels, **options):
    profile = {"driver": "GTiff", "width": pixels.shape[2], "height": pixels.shape[1],
               "count": pixels.shape[0], "dtype": pixels.dtype, "crs": "EPSG:2056",
               "transform": TRANSFORM, "compress": "deflate", **options}
    with rasterio.open(path, "w", **profile) as target:
        target.write(pixels)
    return path


@pytest.mark.parametrize("bits,endian,layout,count,tiled", list(itertools.product(
    (32, 64), ("LITTLE", "BIG"), ("pixel", "band"), (1, 3), (False, True))))
def test_float_predictor_matches_native_gdal_byte_for_byte(tmp_path, bits, endian, layout, count, tiled):
    dtype = np.dtype(f"float{bits}")
    expected = np.random.default_rng(13).normal(size=(count, 17, 19)).astype(dtype)
    expected.reshape(-1)[:8] = [0, -0., np.inf, -np.inf, np.nan, np.finfo(dtype).max,
                               np.finfo(dtype).tiny, np.nextafter(dtype.type(0), dtype.type(1))]
    path = write_tiff(tmp_path / "elevation.tif", expected, predictor=3, interleave=layout,
                      ENDIANNESS=endian, tiled=tiled,
                      **({"blockxsize": 16, "blockysize": 16} if tiled else {"blockysize": 3}))
    with rasterio.open(path) as native, browser_raster.open_raster(path) as browser:
        assert browser.transform == native.transform
        assert browser.crs == native.crs
        assert browser.count == count
        # Float equality would miss signed zero and the NaN payload.
        assert browser.read().tobytes() == native.read().tobytes() == expected.tobytes()
    assert browser.closed


@pytest.mark.parametrize("dtype,endian,layout", list(itertools.product(
    ("uint8", "uint16", "int16", "uint32"), ("LITTLE", "BIG"), ("pixel", "band"))))
def test_integer_predictor_preserves_wraparound_and_channel_stride(tmp_path, dtype, endian, layout):
    values = np.random.default_rng(9).integers(0, 2**32, size=(3, 19, 21), dtype=np.uint32).astype(dtype)
    path = write_tiff(tmp_path / "codes.tif", values, predictor=2, interleave=layout,
                      ENDIANNESS=endian, tiled=True, blockxsize=16, blockysize=16)
    with browser_raster.open_raster(path) as source:
        np.testing.assert_array_equal(source.read(), values)


@pytest.mark.parametrize("photometric", ["RGB", "YCBCR"])
def test_jpeg_tiles_match_native_gdal_and_preserve_black_pixels(tmp_path, photometric):
    values = np.random.default_rng(72).integers(0, 256, size=(3, 43, 51), dtype=np.uint8)
    values[:, :16, :16] = 0
    path = write_tiff(tmp_path / "rgb.tif", values, compress="jpeg", photometric=photometric,
                      tiled=True, blockxsize=16, blockysize=16, jpeg_quality=90)
    with rasterio.open(path) as native, browser_raster.open_raster(path) as browser:
        np.testing.assert_array_equal(browser.read(), native.read())
        np.testing.assert_array_equal(browser.dataset_mask(), native.dataset_mask())
        assert browser.colorinterp == native.colorinterp
        assert np.all(browser.dataset_mask()[:16, :16] == 255)


def test_crop_reads_only_intersecting_tiles_and_keeps_georeferencing(tmp_path, monkeypatch):
    values = np.arange(256**2, dtype=np.float32).reshape(1, 256, 256)
    path = write_tiff(tmp_path / "national.tif", values, predictor=3, tiled=True,
                      blockxsize=16, blockysize=16, BIGTIFF="YES", nodata=-9999)
    with rasterio.open(path, "r+") as target:
        target.scales = (0.25,)
        target.offsets = (-12.5,)
    seen = []
    decode = browser_raster._segment
    monkeypatch.setattr(browser_raster, "_segment", lambda page, index, *args:
                        (seen.append(index), decode(page, index, *args))[1])
    bounds = (2600080, 1200156, 2600092, 1200168)
    with browser_raster.open_raster(path, bounds) as source:
        assert source.shape == (20, 20)  # AOI plus a four-pixel interpolation halo.
        assert source.transform == TRANSFORM * Affine.translation(76, 84)
        assert source.nodata == -9999
        assert source.scales == (.25,)
        assert source.offsets == (-12.5,)
        np.testing.assert_array_equal(source.read(), values[:, 84:104, 76:96])
    assert seen == [84, 85, 100, 101]  # Four tiles, not the entire national raster.


@pytest.mark.parametrize("internal", [True, False])
def test_masks_and_alpha_survive_the_codec_bridge(tmp_path, internal):
    values = np.random.default_rng(1).integers(0, 256, size=(4, 32, 48), dtype=np.uint8)
    values[3] = 255
    values[3, 12:16, 12:16] = 0
    path = write_tiff(tmp_path / "masked.tif", values, predictor=2, tiled=True,
                      blockxsize=16, blockysize=16, photometric="RGB", ALPHA="YES")
    mask = np.full((32, 48), 255, dtype=np.uint8)
    mask[5:10, 6:12] = 0
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=internal):
        with rasterio.open(path, "r+") as target:
            target.write_mask(mask)
    with rasterio.open(path) as native, browser_raster.open_raster(path) as browser:
        np.testing.assert_array_equal(browser.read(), native.read())
        np.testing.assert_array_equal(browser.dataset_mask(), native.dataset_mask())
        assert browser.colorinterp == native.colorinterp


@pytest.mark.parametrize("compression", ["none", "lzw"])
def test_supported_image_codec_with_deflate_mask_uses_bounded_native_pixels(tmp_path, monkeypatch, compression):
    values = np.arange(64 * 64, dtype=np.float32).reshape(1, 64, 64)
    path = write_tiff(tmp_path / "masked-native.tif", values, compress=compression,
                      tiled=True, blockxsize=16, blockysize=16)
    mask = np.full((64, 64), 255, dtype="uint8")
    mask[22:30, 16:24] = 0
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
        with rasterio.open(path, "r+") as target:
            target.write_mask(mask)
    decode = browser_raster._window_pixels

    def mask_only(page, *args):
        assert page.is_mask, "supported image pixels should use GDAL"
        return decode(page, *args)

    monkeypatch.setattr(browser_raster, "_window_pixels", mask_only)
    bounds = (2600012, 1200220, 2600032, 1200240)
    with browser_raster.open_raster(path, bounds) as source:
        assert source.shape == (28, 28)
        np.testing.assert_array_equal(source.read(), values[:, 12:40, 8:36])
        np.testing.assert_array_equal(source.dataset_mask(), mask[12:40, 8:36])


@pytest.mark.parametrize("transform", [TRANSFORM, TRANSFORM * Affine.rotation(7)])
def test_cropped_dem_reprojection_matches_desktop(tmp_path, monkeypatch, transform):
    values = np.random.default_rng(7).normal(500, 2, size=(1, 64, 64)).astype("float32")
    path = write_tiff(tmp_path / "dem.tif", values, predictor=3, transform=transform)
    bounds = (2600012, 1200220, 2600032, 1200240)
    args = ([path], bounds, 1, (20, 20), [], None)
    expected = processing._read_height_grid(*args)
    monkeypatch.setattr(processing, "sys", SimpleNamespace(platform="emscripten"))
    actual = processing._read_height_grid(*args)
    np.testing.assert_allclose(actual, expected, atol=1e-5, rtol=0, equal_nan=True)


def test_cropped_jpeg_reprojection_and_coverage_match_desktop(tmp_path, monkeypatch):
    values = np.random.default_rng(3).integers(0, 256, size=(3, 64, 64), dtype=np.uint8)
    path = write_tiff(tmp_path / "photo.tif", values, compress="jpeg", photometric="YCBCR",
                      tiled=True, blockxsize=16, blockysize=16)
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
        with rasterio.open(path, "r+") as target:
            mask = np.full((64, 64), 255, dtype="uint8")
            mask[22:30, 16:24] = 0
            target.write_mask(mask)
    bounds = (2600012, 1200220, 2600032, 1200240)
    expected = orthophoto.read_orthophoto([path], bounds, 2, (10, 10), [])
    monkeypatch.setattr(orthophoto, "sys", SimpleNamespace(platform="emscripten"))
    actual = orthophoto.read_orthophoto([path], bounds, 2, (10, 10), [])
    np.testing.assert_array_equal(actual.rgb, expected.rgb)
    np.testing.assert_array_equal(actual.valid, expected.valid)
    assert np.any(~actual.valid)


def test_official_bathymetry_crs_exception_remains_valid(tmp_path, monkeypatch):
    values = np.arange(16 * 16, dtype=np.float32).reshape(1, 16, 16)
    path = write_tiff(tmp_path / "bathy.tif", values, crs=None, predictor=3)
    bounds = (2600000, 1200240, 2600016, 1200256)
    receipt = {str(path.resolve()): {"collection": "ch.swisstopo.swissbathy3d", "proj:epsg": 2056}}
    monkeypatch.setattr(processing, "sys", SimpleNamespace(platform="emscripten"))
    warnings = []
    actual = processing._read_height_grid([path], bounds, 1, (16, 16), warnings, None, receipt)
    np.testing.assert_array_equal(actual, values[0])
    assert any("Downloadnachweis" in message for message in warnings)
    with pytest.raises(ValueError, match="Koordinatensystem"):
        processing._read_height_grid([path], bounds, 1, (16, 16), [], None)


def test_compressed_cog_uses_bounded_range_reader(tmp_path, monkeypatch):
    values = np.random.default_rng(2).random((1, 1024, 1024), dtype=np.float32)
    path = write_tiff(tmp_path / "large.tif", values, predictor=3, tiled=True,
                      blockxsize=64, blockysize=64)
    data = path.read_bytes()
    calls = []

    def load(self, number):
        calls.append(number)
        return data[number * 262144:(number + 1) * 262144]

    monkeypatch.setattr(browser_cog.RangeFile, "_load", load)
    bounds = (2600080, 1200156, 2600092, 1200168)
    with browser_cog.open_cog("https://example.invalid/large.tif", len(data), bounds) as source:
        np.testing.assert_array_equal(source.read(), values[:, 84:104, 76:96])
    assert len(set(calls)) <= 3
    assert len(set(calls)) * 262144 < len(data) // 2


def test_corrupt_or_oversize_segments_fail_before_large_allocation(tmp_path, monkeypatch):
    for data, expected in [(zlib.compress(b"x" * 100), 99), (zlib.compress(b"x"), 2),
                           (zlib.compress(b"x") + b"trailing", 1), (zlib.compress(b"x")[:-1], 1)]:
        with pytest.raises(ValueError, match="Deflate-Block"):
            browser_raster._inflate(data, expected)
    values = np.ones((1, 32, 32), dtype="float32")
    path = write_tiff(tmp_path / "budget.tif", values, predictor=3, tiled=True,
                      blockxsize=16, blockysize=16)
    with monkeypatch.context() as patch:
        patch.setattr(browser_raster, "MAX_WINDOW_BYTES", 100)
        patch.setattr(browser_raster, "_segment", lambda *_: pytest.fail("budget checked after decoding"))
        with pytest.raises(ValueError, match="256 MiB"):
            with browser_raster.open_raster(path):
                pass
    with monkeypatch.context() as patch:
        patch.setattr(browser_raster, "MAX_SEGMENT_BYTES", 100)
        with pytest.raises(ValueError, match="64 MiB"):
            with browser_raster.open_raster(path):
                pass
    monkeypatch.setattr(browser_raster, "_segment", lambda *_: np.zeros((8, 8, 1), dtype="float32"))
    with pytest.raises(ValueError, match="Pixelfenster"):
        with browser_raster.open_raster(path):
            pass


def test_native_lzw_and_non_tiff_paths_use_gdal_without_transcoding(tmp_path, monkeypatch):
    values = np.ones((1, 16, 16), dtype="float32")
    path = write_tiff(tmp_path / "lzw.tif", values, compress="lzw", predictor=3)
    monkeypatch.setattr(browser_raster, "_window_pixels", lambda *_: pytest.fail("LZW was transcoded"))
    with browser_raster.open_raster(path) as source:
        np.testing.assert_array_equal(source.read(), values)
    # Existing GDAL-supported local formats such as ASCII grids remain supported.
    asc = tmp_path / "dem.asc"
    with rasterio.open(asc, "w", driver="AAIGrid", width=16, height=16, count=1,
                       dtype="float32", crs="EPSG:2056", transform=TRANSFORM) as target:
        target.write(values)
    with browser_raster.open_raster(asc) as source:
        np.testing.assert_array_equal(source.read(), values)
