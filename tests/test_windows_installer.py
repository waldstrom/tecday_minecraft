"""Run the shipped Windows launchers against the legacy conda-env argument contract."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


@pytest.mark.skipif(os.name != "nt", reason="Windows batch and Windows PowerShell integration")
def test_install_then_update_with_legacy_conda(tmp_path):
    source = Path(__file__).resolve().parents[1]
    repo = tmp_path / "GeoCraft Studio"
    shutil.copytree(source / "scripts", repo / "scripts")
    for name in ("Install_Conda.bat", "Update_Environment.bat", "environment.yml"):
        shutil.copyfile(source / name, repo / name)

    shim = tmp_path / "conda.bat"
    probe = tmp_path / "record_conda.py"
    shim.write_text(f'@echo off\n"{sys.executable}" "{probe}" %*\nexit /b %errorlevel%\n')
    probe.write_text(
        'import argparse, json, os, sys\n'
        'from pathlib import Path\n'
        'args = sys.argv[1:]\n'
        'with open(os.environ["TEST_CONDA_LOG"], "a") as log:\n'
        '    print(json.dumps([args, os.environ.get("CONDA_ALWAYS_YES")]), file=log)\n'
        'if args[0] == "env":\n'
        '    parser = argparse.ArgumentParser()\n'
        '    parser.add_argument("action", choices=["create", "update"])\n'
        '    parser.add_argument("--prefix", required=True, type=Path)\n'
        '    parser.add_argument("--file", required=True, type=Path)\n'
        '    cfg = parser.parse_args(args[1:])\n'
        '    assert cfg.file.is_file()\n'
        '    (cfg.prefix / "conda-meta").mkdir(parents=True, exist_ok=True)\n'
        '    (cfg.prefix / "python.exe").touch()\n',
        encoding="utf-8",
    )
    log = tmp_path / "conda.jsonl"
    env = dict(os.environ, CONDA_EXE=str(shim), LOCALAPPDATA=str(tmp_path / "App Data"),
               TEST_CONDA_LOG=str(log), CONDA_ALWAYS_YES="false")
    for launcher in ("Install_Conda.bat", "Update_Environment.bat"):
        proc = subprocess.run(["cmd.exe", "/d", "/c", launcher], cwd=repo, env=env,
                              input=b"\r\n", capture_output=True, timeout=60)
        assert proc.returncode == 0, proc.stdout + proc.stderr

    record = json.loads((repo / ".geocraft-install.json").read_text(encoding="utf-8-sig"))
    prefix = record["env_prefix"]
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(calls) == 6
    for offset, action, confirmation in [(0, "create", "true"), (3, "update", "false")]:
        args, setting = calls[offset]
        assert args == ["env", action, "--prefix", prefix, "--file", str(repo / "environment.yml")]
        assert setting == confirmation
        for index, module in [(offset + 1, "pip"), (offset + 2, "geocraft")]:
            args, setting = calls[index]
            assert args[:7] == ["run", "--no-capture-output", "--prefix", prefix, "python", "-m", module]
            assert setting == "false"
