"""Console entry point. The Windows launcher uses this exact path too."""
from __future__ import annotations

import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import secrets
import socket
import sys
import threading
import time
from urllib.error import URLError
from urllib.request import Request, urlopen
import webbrowser

from . import __version__


def default_data_dir() -> Path:
    configured = os.environ.get("GEOCRAFT_DATA_DIR")
    return Path(configured).expanduser() if configured else Path(__file__).resolve().parents[2] / "data"


def _live_instance(root: Path):
    try:
        value = json.loads((root / "service.json").read_text(encoding="utf-8"))
        url = value.get("url", "")
        if not url.startswith("http://127.0.0.1:"):
            return None
        with urlopen(url + "/api/status", timeout=2) as response:
            status = json.load(response)
        if status.get("application") == "geocraft-studio" and Path(status["data_dir"]).resolve() == root.resolve():
            return value
    except (OSError, ValueError, KeyError, URLError):
        return None
    return None


def _logging(root: Path):
    handlers = [
        logging.StreamHandler(),
        RotatingFileHandler(root / "server.log", maxBytes=3_000_000, backupCount=3, encoding="utf-8"),
    ]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)


def _acquire_instance_lock(root: Path):
    """OS releases this lock after a crash; no stale PID killing is necessary."""
    handle = (root / "service.lock").open("a+b")
    if handle.tell() == 0:
        handle.write(b"\0")
        handle.flush()
    handle.seek(0)
    try:
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def serve(args):
    import uvicorn
    from .server import create_app
    root = args.data_dir.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    instance = _live_instance(root)
    if instance:
        print("GeoCraft Studio läuft bereits:", instance["url"])
        if args.open_browser:
            webbrowser.open(instance["url"])
        return 0
    instance_lock = _acquire_instance_lock(root)
    if instance_lock is None:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            instance = _live_instance(root)
            if instance:
                print("GeoCraft Studio läuft bereits:", instance["url"])
                if args.open_browser:
                    webbrowser.open(instance["url"])
                return 0
            time.sleep(0.25)
        print("Ein GeoCraft-Dienst startet oder beendet sich noch. Bitte dessen Konsolenfenster prüfen.")
        return 1
    _logging(root)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # Binding before starting Uvicorn avoids a free-port probe race.
    for port in range(args.port, min(args.port + 20, 65536)):
        try:
            sock.bind(("127.0.0.1", port))
            break
        except OSError:
            continue
    else:
        raise RuntimeError("Kein freier lokaler Port gefunden. Mit --port einen anderen Startport wählen.")
    sock.listen(128)
    token = secrets.token_urlsafe(32)
    config = uvicorn.Config(app=None, log_level="info", host="127.0.0.1", port=port, access_log=False)
    server = uvicorn.Server(config)
    app = create_app(root, lambda: setattr(server, "should_exit", True), token)
    server.config.app = app
    url = f"http://127.0.0.1:{port}"
    info = dict(url=url, pid=os.getpid(), token=token, data_dir=str(root), version=__version__)
    (root / "service.json").write_text(json.dumps(info), encoding="utf-8")
    try:
        os.chmod(root / "service.json", 0o600)
    except OSError:
        pass
    print(f"\nGeoCraft Studio {__version__}\nDashboard: {url}\nDaten: {root}\n"
          "Dieses Fenster offen lassen. Beenden: Strg+C oder Stop_Dashboard.bat.\n", flush=True)

    def ready_browser():
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and not server.should_exit:
            try:
                with urlopen(url + "/api/status", timeout=1) as response:
                    if response.status == 200:
                        webbrowser.open(url)
                        return
            except OSError:
                time.sleep(0.25)
    if args.open_browser:
        threading.Thread(target=ready_browser, daemon=True).start()
    try:
        server.run(sockets=[sock])
    finally:
        sock.close()
        instance_lock.close()
        try:
            current = json.loads((root / "service.json").read_text(encoding="utf-8"))
            if current.get("token") == token:
                (root / "service.json").unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
    return 0


def stop(args):
    root = args.data_dir.expanduser().resolve()
    instance = _live_instance(root)
    if not instance:
        print("Kein laufender GeoCraft-Dienst für dieses Datenverzeichnis gefunden.")
        return 0
    request = Request(instance["url"] + "/api/shutdown", data=b"{}",
                      headers={"Content-Type": "application/json", "X-GeoCraft-Token": instance["token"]})
    with urlopen(request, timeout=5) as response:
        print(json.load(response)["message"])
    return 0


def doctor(args):
    from .server import dependency_versions
    result = {"version": __version__, "python": sys.version, "data_dir": str(args.data_dir.resolve()),
              "dependencies": dependency_versions()}
    try:
        import pyogrio
        drivers = pyogrio.list_drivers()
        result["vector_drivers"] = {k: drivers.get(k) for k in ("OpenFileGDB", "GPKG", "ESRI Shapefile", "DXF")}
        if not drivers.get("OpenFileGDB"):
            result["warning"] = "OpenFileGDB fehlt. Gebäudedownloads können nicht gelesen werden."
    except Exception as exc:
        result["driver_error"] = str(exc)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if all(v["available"] for v in result["dependencies"].values()) and not result.get("driver_error") and not result.get("warning") else 1


def main():
    parser = argparse.ArgumentParser(description="GeoCraft Studio – Geodaten werden Minecraft.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("serve", "stop", "doctor"):
        p = sub.add_parser(name)
        p.add_argument("--data-dir", type=Path, default=default_data_dir())
        if name == "serve":
            p.add_argument("--port", type=int, default=8765)
            p.add_argument("--open-browser", action="store_true")
        p.set_defaults(func={"serve": serve, "stop": stop, "doctor": doctor}[name])
    args = parser.parse_args()
    if args.command == "serve" and not 1024 <= args.port <= 65515:
        parser.error("--port muss zwischen 1024 und 65515 liegen.")
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        logging.exception("GeoCraft konnte den Befehl nicht ausführen")
        print(f"\nFehler: {exc}\n", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
