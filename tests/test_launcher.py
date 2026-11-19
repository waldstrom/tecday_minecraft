"""Exercise the actual local service process, not only the ASGI test adapter."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

from geocraft.__main__ import _acquire_instance_lock


def test_os_lock_prevents_two_services(tmp_path):
    first = _acquire_instance_lock(tmp_path)
    assert first is not None
    try:
        assert _acquire_instance_lock(tmp_path) is None
    finally:
        first.close()
    again = _acquire_instance_lock(tmp_path)
    assert again is not None
    again.close()


def test_real_service_start_reopen_and_stop(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # CLI reserves the next 20 ports, so stay below its validated upper bound.
    if port > 65515:
        port = 18765
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONUTF8"] = "1"
    args = [sys.executable, "-m", "geocraft"]
    proc = subprocess.Popen(
        args + ["serve", "--data-dir", str(tmp_path), "--port", str(port)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
    )
    try:
        deadline = time.monotonic() + 20
        info = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise AssertionError(proc.stdout.read())
            try:
                info = json.loads((tmp_path / "service.json").read_text())
                with urlopen(info["url"] + "/api/status", timeout=1) as response:
                    assert json.load(response)["application"] == "geocraft-studio"
                break
            except (OSError, ValueError):
                time.sleep(.1)
        else:
            raise AssertionError("Service did not become ready")
        with urlopen(info["url"] + "/", timeout=2) as response:
            assert b"GeoCraft" in response.read()
        duplicate = subprocess.run(args + ["serve", "--data-dir", str(tmp_path), "--port", str(port)],
                                   env=env, capture_output=True, text=True, encoding="utf-8", timeout=10)
        assert duplicate.returncode == 0, duplicate.stderr
        assert "bereits" in duplicate.stdout
        stopped = subprocess.run(args + ["stop", "--data-dir", str(tmp_path)],
                                 env=env, capture_output=True, text=True, encoding="utf-8", timeout=10)
        assert stopped.returncode == 0, stopped.stderr
        assert proc.wait(timeout=10) == 0, proc.stdout.read()
        assert not (tmp_path / "service.json").exists()
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
