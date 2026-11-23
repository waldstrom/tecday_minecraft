"""Seekable, bounded national raster access for GDAL's Python opener in a worker."""
import io
import operator
from contextlib import contextmanager
from functools import lru_cache
from urllib.parse import urlencode

import rasterio


class RangeFile(io.RawIOBase):
    def __init__(self, url, size):
        super().__init__()
        size = operator.index(size)
        if size <= 0:
            raise ValueError("Die COG-Dateigröße muss positiv sein.")
        self.url = url
        self.size = size
        self.position = 0
        self.block = lru_cache(maxsize=16)(self._load)

    def _load(self, number):
        from js import XMLHttpRequest, Uint8Array, URL, location
        start = number * 262144
        end = min(start + 262143, self.size - 1)
        query = urlencode({"url": self.url, "start": start, "end": end})
        req = XMLHttpRequest.new()
        req.open("GET", URL.new("./_cog?" + query, location.href).href, False)
        req.responseType = "arraybuffer"
        # This runs in a dedicated worker, where synchronous XHR timeouts are
        # supported. Allow the range service's 45 s timeout to report first.
        req.timeout = 60000
        req.send()
        if req.status != 200 or req.response is None or req.response.byteLength != end-start+1:
            raise OSError(f"LFI-Teilabruf fehlgeschlagen (HTTP {req.status}). Lokalen LV95-Ausschnitt zuweisen.")
        return bytes(Uint8Array.new(req.response).to_py())

    def readable(self):
        self._checkClosed()
        return True

    def seekable(self):
        self._checkClosed()
        return True

    def tell(self):
        self._checkClosed()
        return self.position

    def seek(self, offset, whence=0):
        self._checkClosed()
        offset, whence = operator.index(offset), operator.index(whence)
        if whence not in (io.SEEK_SET, io.SEEK_CUR, io.SEEK_END):
            raise ValueError("Ungültiger Ausgangspunkt für seek().")
        pos = (0, self.position, self.size)[whence] + offset
        if pos < 0:
            raise OSError("Negative Dateiposition")
        self.position = pos
        return pos

    def read(self, size=-1):
        self._checkClosed()
        size = -1 if size is None else operator.index(size)
        remaining = max(0, self.size - self.position)
        size = remaining if size < 0 else min(size, remaining)
        if size > 32 * 1024**2:
            raise OSError("Zu großer einzelner GDAL-Leseauftrag")
        pieces = []
        while size:
            number, offset = divmod(self.position, 262144)
            block = self.block(number)
            expected = min(262144, self.size - number * 262144)
            if len(block) != expected:
                raise OSError("Unvollständiger COG-Teilabruf.")
            part = block[offset:offset+size]
            pieces.append(part)
            self.position += len(part)
            size -= len(part)
        return b"".join(pieces)

    def readinto(self, buffer):
        part = self.read(len(buffer))
        buffer[:len(part)] = part
        return len(part)

    def close(self):
        if hasattr(self, "block"):
            self.block.cache_clear()
        super().close()


def open_cog(url, size, bounds=None):
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise ValueError("Dateigröße des nationalen COG fehlt. Lokalen LV95-Ausschnitt zuweisen.")
    def opener(filename, mode="rb"):
        if str(filename) != "lfisource.tif":
            raise FileNotFoundError(filename)
        return RangeFile(url, int(size))
    @contextmanager
    def open_window():
        from .browser_raster import open_raster
        with RangeFile(url, size) as stream:
            with open_raster(stream, bounds, native_open=lambda: rasterio.open("lfisource.tif", opener=opener)) as source:
                yield source
    return open_window()
