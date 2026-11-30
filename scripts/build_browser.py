"""Rebuild the FTP distribution or materialize its pinned WebAssembly runtime."""
import argparse
import concurrent.futures
import hashlib
import io
import json
import re
import shutil
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
BROWSER = ROOT / "browser"
ENGINE = ROOT / "src" / "geocraft"
VERSION = "0.29.3"
CDN = f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full/"
PACKAGES = ["numpy", "scipy", "shapely", "rasterio", "fiona", "pyproj", "pillow",
            "pydantic", "sqlite3", "requests", "google-crc32c", "lzma"]


def artifacts(*, vendored=False):
    extra = json.loads((BROWSER / "vendor/tifffile.json").read_text(encoding="utf8"))
    wheel = (BROWSER / "vendor" / extra["file"]).read_bytes()
    if hashlib.sha256(wheel).hexdigest() != extra["sha256"]:
        raise ValueError("Bundled tifffile wheel does not match its pinned SHA256")
    wheels = [{"file": "./vendor/" + extra["file"], "sha256": extra["sha256"]}]
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        sources = list(ENGINE.glob("*.py")) + list((ENGINE / "fonts").glob("*.ttf")) + list((ENGINE / "fonts").glob("*.txt"))
        for path in sorted(sources):
            # Stored entries are byte-for-byte reproducible across Python/zlib
            # versions on Windows and Linux. The GIS runtime dwarfs this bundle.
            info = zipfile.ZipInfo("geocraft/" + path.relative_to(ENGINE).as_posix())
            info.create_system = 3
            info.external_attr = 0o600 << 16
            z.writestr(info, path.read_bytes(), zipfile.ZIP_STORED)
    source = (ENGINE / "web/index.html").read_text(encoding="utf8")
    controls = source.split('<div class="color-story">', 1)[1].split('<div class="field-grid two">', 1)[1]
    controls = '<div class="field-grid two">' + controls.split('<div class="build-summary">', 1)[0]
    controls = re.sub(r'<button[^>]*id="relief-check".*?</button>|<output id="relief-readout".*?</output>', '', controls)
    controls = controls.replace('<option value="1">1 m', '<option value="1" selected>1 m').replace('value="2" selected>2 m', 'value="2">2 m')
    controls = re.sub(r'<p id="world-budget".*?</p>', '', controls)
    template = (BROWSER / "index.html").read_text(encoding="utf8")
    if template.count("<!-- world-controls -->") != 1:
        raise ValueError("Browser template must contain exactly one world-controls marker")
    rendered = template.replace("<!-- world-controls -->", controls)
    yield "index.html", ("\n".join(line.rstrip() for line in rendered.splitlines()) + "\n").encode()
    yield "geocraft.zip", archive.getvalue()
    yield "runtime-config.js", ("self.GEOCRAFT_RUNTIME = " + json.dumps({"cdn": "./runtime/" if vendored else CDN, "packages": PACKAGES, "wheels": wheels}) + ";\n").encode()
    yield "vendor/" + extra["file"], wheel
    for name in ["LICENSE.tifffile.txt", "tifffile.json"]:
        yield "vendor/" + name, (BROWSER / "vendor" / name).read_bytes()
    for name in ["worker.js", "app.js", "wizard.js", "tlm-cache.js", "tlm-worker.js", "style.css", "ranges.js", "fhnw-logo.svg"]:
        yield name, (BROWSER / name).read_bytes()


def vendor(destination=DIST, *, check=False):
    directory = destination / "runtime"
    if not check:
        directory.mkdir(parents=True, exist_ok=True)
    def fetch(name, digest=None):
        dest = directory / name
        if dest.exists() and (digest is None or hashlib.sha256(dest.read_bytes()).hexdigest() == digest):
            return
        if check:
            raise ValueError(f"Missing or invalid runtime file: {name}")
        temp = dest.with_name(dest.name + ".part")
        for attempt in range(3):
            try:
                with urllib.request.urlopen(CDN + name, timeout=60) as response, temp.open("wb") as out:
                    shutil.copyfileobj(response, out)
                if digest and hashlib.sha256(temp.read_bytes()).hexdigest() != digest:
                    raise ValueError(f"SHA256 mismatch for {name}")
                temp.replace(dest)
                return
            except (OSError, ValueError):
                temp.unlink(missing_ok=True)
                if attempt == 2:
                    raise
    fetch("pyodide-lock.json")
    packages = json.loads((directory / "pyodide-lock.json").read_bytes())["packages"]
    pending, chosen = list(PACKAGES), {}
    while pending:
        key = pending.pop().lower().replace("_", "-")
        if key not in chosen:
            chosen[key] = packages[key]
            pending.extend(chosen[key]["depends"])
    files = [(item["file_name"], item["sha256"]) for item in chosen.values()]
    files += [(name, None) for name in ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip")]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda pair: fetch(*pair), files))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--vendor", action="store_true", help="include runtime for deployment without a CDN")
    parser.add_argument("--check", action="store_true", help="check that tracked dist matches the sources")
    parser.add_argument("--output", type=Path, default=DIST, help="output folder (default: dist)")
    args = parser.parse_args()
    if not args.check:
        args.output.mkdir(parents=True, exist_ok=True)
    for filename, data in artifacts(vendored=args.vendor):
        target = args.output / filename
        if args.check:
            if not target.is_file() or target.read_bytes() != data:
                raise SystemExit(f"Stale distribution: {filename}")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    if args.vendor:
        vendor(args.output, check=args.check)
