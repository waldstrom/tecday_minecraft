"""Exercise the distributed app in Chromium, including its real WASM worker.

Run after `python -m playwright install chromium`. GIS test dependencies are
already provided by the project's development/CI environment. --runtime can
serve a previously vendored, pinned Pyodide runtime without downloading it.
"""
from __future__ import annotations

import argparse
import functools
import io
import json
import os
import struct
import tempfile
import threading
import time
import zipfile
import zlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import fiona
import nbtlib
import numpy as np
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import Polygon, mapping


def fixture(directory):
    dem = directory / "terrain.tif"
    with rasterio.open(dem, "w", driver="GTiff", width=48, height=32, count=1,
                       dtype="float32", crs="EPSG:2056", compress="deflate", predictor=3,
                       transform=from_origin(2600000, 1200032, 1, 1)) as dst:
        dst.write(np.full((32, 48), 500, dtype="float32"), 1)
    photo = directory / "orthophoto.tif"
    with rasterio.open(photo, "w", driver="GTiff", width=48, height=32, count=3,
                       dtype="uint8", crs="EPSG:2056", compress="jpeg", photometric="ycbcr",
                       tiled=True, blockxsize=16, blockysize=16,
                       transform=from_origin(2600000, 1200032, 1, 1)) as dst:
        rgb = np.empty((3, 32, 48), dtype="uint8")
        rgb[:] = np.array([60, 110, 40], dtype="uint8")[:, None, None]
        dst.write(rgb)
    gdb = directory / "buildings.gdb"
    schema = {"geometry": "3D Polygon", "properties": {"name": "str"}}
    roof = Polygon([(2600010, 1200010, 506), (2600020, 1200010, 508),
                    (2600020, 1200020, 508), (2600010, 1200020, 506)])
    with fiona.open(gdb, "w", driver="OpenFileGDB", layer="building_solid",
                    schema=schema, crs="EPSG:2056") as dst:
        dst.write({"geometry": mapping(roof), "properties": {"name": "Testhaus"}})
    archive = directory / "buildings.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for path in sorted(gdb.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(directory).as_posix())
    return dem, archive, photo


def java_chunks(archive, suffix):
    for name in archive.namelist():
        if f"/{suffix}/" not in name or not name.endswith(".mca"):
            continue
        data = archive.read(name)
        for slot in range(1024):
            entry = data[slot * 4:slot * 4 + 4]
            sector = int.from_bytes(entry[:3], "big")
            if sector:
                length = struct.unpack_from(">I", data, sector * 4096)[0]
                assert data[sector * 4096 + 4] == 2
                raw = zlib.decompress(data[sector * 4096 + 5:sector * 4096 + 4 + length])
                yield nbtlib.File.parse(io.BytesIO(raw))


def verify_exports(files, destination):
    java = next(p for p in files if p.suffix == ".zip")
    bedrock = next(p for p in files if p.suffix == ".mcworld")
    metadata_path = next(p for p in files if p.name == "metadata.json")
    metadata = json.loads(metadata_path.read_text())
    assert metadata["demo"] is False
    assert metadata["features"]["buildings"] > 0
    assert metadata["orthophoto"]["coverage_fraction"] == 1
    assert metadata["coloring"]["mode"] == "orthophoto"
    expected_mobs = sum(metadata["world"]["creatures"].values())
    assert expected_mobs > 0
    with zipfile.ZipFile(java) as z:
        assert z.testzip() is None
        chunks = list(java_chunks(z, "region"))
        assert len(chunks) == 8  # 48 columns centered on x=0 span four chunks.
        assert {(int(c["xPos"]), int(c["zPos"])) for c in chunks} == {
            (x, z) for x in range(-2, 2) for z in range(-1, 1)}
        java_mobs = sum(len(c["Entities"]) for c in java_chunks(z, "entities"))
    with zipfile.ZipFile(bedrock) as z:
        assert z.testzip() is None
        z.extractall(destination / "bedrock")
    import plyvel
    with plyvel.DB(str(destination / "bedrock" / "db"), create_if_missing=False) as db:
        actors = list(db.iterator(prefix=b"actorprefix"))
        assert len(actors) == java_mobs == expected_mobs
        for _, value in actors:
            actor = nbtlib.File.parse(io.BytesIO(value), byteorder="little")
            assert str(actor["identifier"]).startswith("minecraft:")
    return {"chunks": len(chunks), "creatures": java_mobs,
            "downloads": {p.name: p.stat().st_size for p in files}}


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", type=Path, default=Path(__file__).resolve().parents[1] / "dist")
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="geocraft-browser-") as temp:
        directory = Path(temp)
        output = args.output or directory / "outputs"
        output.mkdir(parents=True, exist_ok=True)
        dem, buildings, photo = fixture(directory)
        config = json.loads((args.dist / "runtime-config.js").read_text().split("=", 1)[1].strip().removesuffix(";"))

        class Handler(SimpleHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                path = unquote(urlsplit(self.path).path)
                if path == "/runtime-config.js" and args.runtime:
                    data = ("self.GEOCRAFT_RUNTIME = " + json.dumps({**config, "cdn": "/__runtime/"}) + ";\n").encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/javascript")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                else:
                    super().do_GET()

            def translate_path(self, path):
                decoded = unquote(urlsplit(path).path)
                if args.runtime and decoded.startswith("/__runtime/"):
                    filename = decoded.removeprefix("/__runtime/")
                    if "/" not in filename and filename not in {"", ".", ".."}:
                        return str(args.runtime / filename)
                return super().translate_path(path)

        server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(args.dist)))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as p:
                options = {"headless": True}
                if os.environ.get("CHROMIUM_PATH"):
                    options["executable_path"] = os.environ["CHROMIUM_PATH"]
                browser = p.chromium.launch(**options)
                page = browser.new_page(viewport={"width": 1280, "height": 900}, accept_downloads=True)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                # The UI's background aerial photo is independent of local-file exports.
                page.route("https://wms.geo.admin.ch/**", lambda route: route.abort())
                # This export fixture uses local files. The startup landscape
                # choice is covered separately and must not fetch national data.
                page.add_init_script("sessionStorage.setItem('geocraft-tlm-choice', 'later')")
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                page.click("#mode-advanced")
                page.locator(".data-cabinet").evaluate("e => e.open = true")
                page.select_option("#source", "local")
                for name, value in {"east": 2600024, "north": 1200016, "width": 48,
                                    "height": 32, "base-y": 16, "terrain-depth": 10,
                                    "creature-density": 64}.items():
                    page.locator("#" + name).evaluate("(e, value) => { e.value = value; e.dispatchEvent(new Event('input', {bubbles:true})); }", str(value))
                page.set_input_files("#files-dem", str(dem))
                page.set_input_files("#files-buildings", str(buildings))
                page.set_input_files("#files-orthophoto", str(photo))
                page.click('[data-step="1"]')
                page.select_option("#resolution", "1")
                page.click('[data-step="2"]')
                page.select_option("#creature-mode", "mixed")
                page.select_option("#edition", "both")
                page.click('[data-step="3"]')
                started = time.monotonic()
                page.click("#generate")
                # Playwright's native-disabled predicate applies to form
                # controls, not the fieldset itself. Verify its DOM property
                # and the inherited disabled state of an actual child input.
                assert page.evaluate("""() => ['Fertig', 'Fehler'].includes(document.getElementById('status').textContent)
                    || (document.getElementById('configuration').disabled && document.getElementById('name').matches(':disabled'))""")
                try:
                    page.wait_for_function("['Fertig', 'Fehler'].includes(document.getElementById('status').textContent)", timeout=300000)
                finally:
                    (output / "browser-terminal.txt").write_text(page.locator("#terminal").text_content())
                    page.screenshot(path=str(output / "browser-desktop.png"), full_page=True)
                assert page.locator("#status").inner_text() == "Fertig", page.locator("#terminal").text_content()
                assert not errors, errors
                assert page.locator("#generate").is_enabled()
                assert page.locator("#stop").is_disabled()
                assert page.locator("#progress").get_attribute("value") == "100"
                files = []
                for link in page.locator("#results a[download]").all():
                    with page.expect_download() as event:
                        link.click()
                    download = event.value
                    target = output / download.suggested_filename
                    download.save_as(target)
                    files.append(target)
                result = verify_exports(files, output)
                result["seconds"] = round(time.monotonic() - started, 2)
                for width in (1280, 390):
                    page.set_viewport_size({"width": width, "height": 900})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Horizontal overflow at {width}px"
                page.screenshot(path=str(output / "browser-mobile.png"), full_page=True)
                (output / "browser-result.json").write_text(json.dumps(result, indent=2))
                print(json.dumps(result, indent=2))
                browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
