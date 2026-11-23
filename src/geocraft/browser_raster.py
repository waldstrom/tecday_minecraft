"""Bounded GeoTIFF codec bridge for the pinned Pyodide GDAL build.

TIFF directories and tags are parsed by pinned, BSD-licensed tifffile. Pyodide's
libtiff lacks ZIP/JPEG codecs, so only the requested pixel window is decoded with
zlib/NumPy/Pillow and passed back to the unchanged GDAL reprojection pipeline.
"""
from contextlib import contextmanager, ExitStack
import io
import math
from pathlib import Path
import zlib

import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import Affine
from rasterio.warp import transform_bounds

MAX_WINDOW_BYTES = 256 * 1024**2
MAX_SEGMENT_BYTES = 64 * 1024**2
FALLBACK_COMPRESSIONS = {7, 8, 32946}


def _float_predictor(raw, shape, dtype):
    """Reverse TIFF Predictor 3, including channel-strided byte-plane carries."""
    dtype = np.dtype(dtype).newbyteorder("=")
    if dtype.kind != "f" or dtype.itemsize not in (2, 4, 8):
        raise ValueError("TIFF-Predictor 3 benötigt Gleitkommazahlen.")
    rows, width, samples = shape
    diff = np.frombuffer(raw, dtype=np.uint8).reshape(rows, -1, samples)
    sums = np.cumsum(diff, axis=1, dtype=np.uint8)
    planes = sums.reshape(rows, dtype.itemsize, width * samples).transpose(0, 2, 1)
    if np.little_endian:
        planes = planes[..., ::-1]
    return np.ascontiguousarray(planes).view(dtype).reshape(shape)


def _inflate(data, expected):
    decoder = zlib.decompressobj()
    raw = decoder.decompress(data, expected + 1)
    if len(raw) != expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError("Beschädigter oder übergroßer TIFF-Deflate-Block.")
    return raw


def _segment(page, index, rows, width, samples):
    """Decode one TIFF tile/strip; never allocate beyond its validated shape."""
    dtype = page.dtype
    bits = int(page.bitspersample)
    if bits != 1 and bits != dtype.itemsize * 8:
        raise ValueError("Nicht unterstützte gepackte TIFF-Pixel im Browser.")
    expected = rows * ((width * samples * bits + 7) // 8)
    offset, length = page.dataoffsets[index], page.databytecounts[index]
    if expected > MAX_SEGMENT_BYTES or length > MAX_SEGMENT_BYTES:
        raise ValueError("Ein TIFF-Block überschreitet das Browserlimit von 64 MiB. Bitte ein gekacheltes Raster verwenden.")
    if not offset or not length:
        return None
    stream = page.parent.filehandle
    stream.seek(offset)
    data = stream.read(length)
    if len(data) != length:
        raise ValueError("Unvollständiger TIFF-Block.")
    compression = int(page.compression)
    if compression == 7:
        from PIL import Image
        if bits != 8 or samples not in (1, 3) or int(page.photometric) not in (1, 2, 6):
            raise ValueError("Im Browser werden JPEG-TIFFs mit 8-Bit-Grau- oder RGB-Werten unterstützt.")
        tables = page.tags.valueof(347)
        if tables:
            if not (tables.startswith(b"\xff\xd8") and tables.endswith(b"\xff\xd9") and data.startswith(b"\xff\xd8")):
                raise ValueError("Ungültige JPEG-Tabellen im GeoTIFF.")
            data = tables[:-2] + data[2:]
        with Image.open(io.BytesIO(data)) as image:
            if image.width > width or image.height > rows:
                raise ValueError("JPEG-TIFF-Block hat eine unerwartete Bildgröße.")
            image = image.convert("RGB" if samples == 3 else "L")
            result = np.asarray(image)
            return result.reshape(image.height, image.width, samples)
    if compression in (8, 32946):
        raw = _inflate(data, expected)
    elif compression == 1:
        raw = data
        if len(raw) != expected:
            raise ValueError("TIFF-Blocklänge stimmt nicht mit den Pixelmaßen überein.")
    else:
        raise ValueError(f"TIFF-Kompression {compression} wird für diese Browser-Maske nicht unterstützt.")
    if bits == 1:
        packed = np.frombuffer(raw, dtype=np.uint8).reshape(rows, -1)
        order = "little" if int(page.fillorder) == 2 else "big"
        return np.unpackbits(packed, axis=1, bitorder=order)[:, :width * samples].reshape(rows, width, samples)
    if int(page.fillorder) != 1:
        raise ValueError("Nicht unterstützte TIFF-Bitreihenfolge.")
    shape = rows, width, samples
    predictor = int(page.predictor)
    if predictor == 3:
        return _float_predictor(raw, shape, dtype)
    result = np.frombuffer(raw, dtype=dtype.newbyteorder(page.parent.byteorder)).reshape(shape)
    if predictor == 2:
        if dtype.kind not in "iu":
            raise ValueError("TIFF-Predictor 2 benötigt Ganzzahlen.")
        return np.cumsum(result, axis=1, dtype=dtype.newbyteorder("="))
    if predictor != 1:
        raise ValueError(f"Nicht unterstützter TIFF-Predictor {predictor}.")
    return result


def _check_window(page, window):
    row0, row1, col0, col1 = window
    dtype, count = page.dtype, int(page.samplesperpixel)
    if dtype is None or dtype.kind not in "buif" or int(page.imagedepth) != 1:
        raise ValueError("GeoTIFF benötigt ein zweidimensionales numerisches Raster.")
    size = (row1 - row0) * (col1 - col0) * count * dtype.itemsize
    if size > MAX_WINDOW_BYTES:
        raise ValueError("Der dekodierte GeoTIFF-Ausschnitt überschreitet 256 MiB. Bitte einen kleineren Ausschnitt "
                         "oder ein lokal auf die gewünschte Auflösung zugeschnittenes Raster wählen.")
    return dtype, count


def _window_pixels(page, window, nodata=None):
    row0, row1, col0, col1 = window
    dtype, count = _check_window(page, window)
    fill = 0 if nodata is None else nodata
    result = np.full((row1 - row0, col1 - col0, count), fill, dtype=dtype)
    separate = int(page.planarconfig) == 2
    width = int(page.tilewidth if page.is_tiled else page.imagewidth)
    height = int(page.tilelength if page.is_tiled else page.rowsperstrip)
    across = math.ceil(page.imagewidth / width)
    down = math.ceil(page.imagelength / height)
    stride = 1 if separate else count
    for plane in range(count if separate else 1):
        for tile_y in range(row0 // height, math.ceil(row1 / height)):
            for tile_x in range(col0 // width, math.ceil(col1 / width)):
                y, x = tile_y * height, tile_x * width
                rows = height if page.is_tiled else min(height, page.imagelength - y)
                index = plane * across * down + tile_y * across + tile_x
                block = _segment(page, index, rows, width, stride)
                if block is None:
                    continue
                top, bottom = max(row0, y), min(row1, y + rows)
                left, right = max(col0, x), min(col1, x + width)
                if block.shape[0] < bottom - y or block.shape[1] < right - x:
                    raise ValueError("TIFF-Block deckt das angeforderte Pixelfenster nicht ab.")
                bands = slice(plane, plane + 1) if separate else slice(None)
                result[top - row0:bottom - row0, left - col0:right - col0, bands] = block[top - y:bottom - y, left - x:right - x]
    return result


def _metadata(page):
    """Let GDAL interpret unchanged GeoTIFF keys using a one-pixel raw probe."""
    import tifffile
    tags = []
    for code in (33550, 33922, 34264, 34735, 34736, 34737, 42112, 42113):
        tag = page.tags.get(code)
        if tag is not None:
            tags.append((code, int(tag.dtype), tag.count, tag.value, False))
    count = int(page.samplesperpixel)
    rgb = count in (3, 4) and int(page.photometric) in (2, 6)
    probe = io.BytesIO()
    dummy = np.zeros((1, 1) if count == 1 else (1, 1, count), page.dtype)
    options = {} if count == 1 else {"planarconfig": "contig"}
    tifffile.imwrite(probe, dummy, metadata=None, photometric="rgb" if rgb else "minisblack",
                     extrasamples=tuple(page.extrasamples) or None, extratags=tags, **options)
    with MemoryFile(probe.getvalue()) as memory, memory.open() as source:
        return {"crs": source.crs, "transform": source.transform, "nodata": source.nodata,
                "scales": source.scales, "offsets": source.offsets, "colorinterp": source.colorinterp}


@contextmanager
def open_raster(path, bounds=None, *, native_open=None, source_crs=None):
    """Open a raster, transcoding only unsupported TIFF codecs inside the AOI.

    bounds is in EPSG:2056. native_open preserves Rasterio's range opener for
    national COGs; passing a file-like object directly to GDAL could copy it all.
    source_crs is only a crop hint for the existing verified bathymetry receipt
    exception. It does not replace a source's CRS or bypass shared validation.
    """
    import tifffile
    native_open = native_open or (lambda: rasterio.open(path))
    if isinstance(path, (str, Path)) and Path(path).suffix.lower() not in (".tif", ".tiff"):
        with native_open() as source:
            yield source
        return
    with tifffile.TiffFile(path) as tif, ExitStack() as stack:
        page = tif.pages[0]
        mask_page = next((item for item in tif.pages if item.is_mask
                          and item.shape[-2:] == (page.imagelength, page.imagewidth)), None)
        if mask_page is None and isinstance(path, (str, Path)) and Path(str(path) + ".msk").is_file():
            mask_tif = stack.enter_context(tifffile.TiffFile(str(path) + ".msk"))
            mask_page = mask_tif.pages[0]
        fallback_pixels = int(page.compression) in FALLBACK_COMPRESSIONS
        fallback_mask = mask_page is not None and int(mask_page.compression) in FALLBACK_COMPRESSIONS
        if not fallback_pixels and not fallback_mask:
            with native_open() as source:
                yield source
            return
        if int(page.tags.valueof(274, 1)) != 1:
            raise ValueError("Bitte GeoTIFFs mit normaler oberer linker Bildorientierung verwenden.")
        meta = _metadata(page)
        transform = meta["transform"]
        if bounds is None:
            window = (0, page.imagelength, 0, page.imagewidth)
        else:
            crop_crs = meta["crs"] or source_crs
            if crop_crs is None:
                raise ValueError("GeoTIFF hat kein Koordinatensystem.")
            west, south, east, north = transform_bounds("EPSG:2056", crop_crs, *bounds, densify_pts=21)
            inverse = ~transform
            corners = [inverse * (x, y) for x in (west, east) for y in (south, north)]
            # Halo retains GDAL's interpolation neighborhood at the cropped edge.
            col0 = max(0, math.floor(min(x for x, _ in corners)) - 4)
            col1 = min(page.imagewidth, math.ceil(max(x for x, _ in corners)) + 4)
            row0 = max(0, math.floor(min(y for _, y in corners)) - 4)
            row1 = min(page.imagelength, math.ceil(max(y for _, y in corners)) + 4)
            if col1 <= col0 or row1 <= row0:
                # A tiny source at its original corner still has no intersection
                # with this AOI; the shared source_window() will skip it.
                window = (0, 1, 0, 1)
            else:
                window = row0, row1, col0, col1
        if fallback_pixels:
            pixels = _window_pixels(page, window, meta["nodata"])
        else:
            # Raw/LZW image pixels remain on GDAL's existing decoder. Only its
            # unsupported compressed mask needs the TIFF bridge.
            _check_window(page, window)
            row0, row1, col0, col1 = window
            with native_open() as source:
                pixels = np.moveaxis(source.read(window=((row0, row1), (col0, col1)), masked=False), 0, -1)
        if pixels.dtype.kind == "b":
            pixels = pixels.astype("uint8")
        row0, row1, col0, col1 = window
        profile = {"driver": "MEM", "width": col1 - col0, "height": row1 - row0,
                   "count": pixels.shape[2], "dtype": pixels.dtype,
                   "crs": meta["crs"], "transform": transform * Affine.translation(col0, row0),
                   "nodata": meta["nodata"]}
        # The MEM driver stores pixels and masks directly. GTiff.write_mask()
        # would invoke the same unavailable ZIP encoder, even on a raw TIFF.
        with rasterio.open("geocraft-window", "w+", **profile) as target:
            target.write(np.moveaxis(pixels, -1, 0))
            del pixels
            target.scales, target.offsets = meta["scales"], meta["offsets"]
            target.colorinterp = meta["colorinterp"]
            if mask_page is not None:
                if mask_page.samplesperpixel != 1:
                    raise ValueError("Bitte eine gemeinsame GeoTIFF-Gültigkeitsmaske für alle Bänder verwenden.")
                mask = _window_pixels(mask_page, window)[:, :, 0]
                target.write_mask(np.where(mask, 255, 0).astype("uint8"))
            yield target
