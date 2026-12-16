"""Invoke the public Bash installer with local Compose, Docker and download fixtures."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from ruamel.yaml import YAML

ROOT = Path(__file__).resolve().parents[1] / "xiaozhi"
INSTALL = ROOT / "scripts/install-xiaozhi-adapter.sh"
SERVER = "xiaozhi-esp32-server"
pytestmark = pytest.mark.skipif(not shutil.which("bash") or os.name == "nt", reason="POSIX installer")


@pytest.fixture
def install(tmp_path, monkeypatch):
    (tmp_path / "compose.yml").write_text(f"""services:
  {SERVER}:
    extra_hosts: {{storage: 192.0.2.1}}
    volumes: ["./data:/opt/{SERVER}/data"]
  {SERVER}-db:
    image: mysql
""")
    (tmp_path / "data").mkdir()
    monkeypatch.setenv("PATH", os.pathsep.join([str(tmp_path), str(Path(sys.executable).parent), os.environ["PATH"]]))
    monkeypatch.delenv("COMPOSE_PROJECT_NAME", raising=False)
    monkeypatch.setenv("ANGEVOICE_ACCESS_KEY", "QA-only:quoted'\"\\key")
    (tmp_path / "curl").write_text(f"""#!/bin/bash
set -eu
cp "{ROOT}/adapters/${{2##*/}}" "$4"
""")
    (tmp_path / "docker").write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
case = os.getenv("FIXTURE")
with open("calls", "a") as log:
    print(" ".join(args), file=log)
server = "xiaozhi-esp32-server"
if args == ["compose", "version"]:
    pass
elif args == ["compose", "-f", "compose.yml", "config", "--format", "json"]:
    print(json.dumps({"name": "fixture"}))
elif args[:5] == ["compose", "-f", "compose.yml", "ps", "-q"]:
    if args[5] == server:
        print("a"*64)
    elif args[5] == server + "-db":
        print("b"*64)
        if case == "multiple":
            print("c"*64)
elif args[0] == "inspect" and ".Config.Labels" in args[2]:
    db = args[-1] == "b"*64
    labels = {"project": "another" if db and case == "foreign" else "fixture",
              "service": server + ("-db" if db else ""),
              "project.working_dir": "/another" if db and case == "directory" else str(Path.cwd()),
              "project.config_files": str(Path.cwd() / "compose.yml")}
    print(json.dumps({"com.docker.compose."+k:v for k,v in labels.items()}))
elif args[:4] == ["exec", "-i", "b"*64, "sh"]:
    sql = sys.stdin.read()
    Path("fixture.sql").write_text(sql)
    if case == "failure":
        sys.exit(1)
    if case != "silent":
        print("AngeVoice:COMMIT")
elif args[0] == "inspect" and "Networks" in args[2]:
    print("fixture_default")
elif args[:4] == ["compose", "-f", "compose.yml", "up"]:
    assert args[4:] == ["-d","--no-deps","--force-recreate",server]
elif args[:5] == ["exec", "-i", "a"*64, "python", "-"]:
    probe = sys.stdin.read()
    compile(probe, "<server-probe>", "exec")
    assert "import angevoice," in probe and "urlopen" in probe and "getaddrinfo" in probe
    if case != "silent-probe":
        print("AngeVoice:CHECKED")
else:
    sys.exit(2)
''')
    for exe in ("docker", "curl"):
        (tmp_path / exe).chmod(0o755)

    def run(*args, case="", ok=True):
        result = subprocess.run(
            ["bash", str(INSTALL), "--yes", "--angevoice-url", "http://example.invalid:8100", *args],
            cwd=tmp_path, env={**os.environ, "FIXTURE": case}, capture_output=True, text=True, timeout=20,
        )
        assert (result.returncode == 0) == ok, result.stdout + result.stderr
        assert "QA-only" not in result.stdout + result.stderr
        return result.stdout + result.stderr

    return run


def test_conservative_defaults_and_preview(install, tmp_path):
    summary = install("--dry-run", "--import-manager", "--restart")
    assert "[dry-run]" in summary and not (tmp_path / "angevoice-adapter").exists()
    install("--set-default", ok=False)
    install("--xiaozhi-dir", "missing", ok=False)
    install()
    assert sorted(p.name for p in (tmp_path / "angevoice-adapter").iterdir()) == sorted(
        p.name for p in (ROOT / "adapters").glob("*.py")
    )
    assert not (tmp_path / "calls").exists()
    assert not (tmp_path / "data/.config.yaml").exists()


def test_local_merge_keeps_other_modules_and_existing_credentials(install, tmp_path, monkeypatch):
    config = tmp_path / "data/.config.yaml"
    config.write_text("# custom settings\nselected_module: {ASR: local, TTS: Other}\nTTS:\n  Other: {voice: original}\n")
    install("--write-config", "--patch-compose")
    settings = YAML().load(config)
    assert settings["selected_module"] == {"ASR": "local", "TTS": "AngeVoiceKokoroStream"}
    assert settings["TTS"]["Other"]["voice"] == "original"
    assert settings["TTS"]["AngeVoiceKokoroStream"]["api_key"] == os.environ["ANGEVOICE_ACCESS_KEY"]
    assert "# custom settings" in config.read_text()
    saved = config.read_bytes()
    monkeypatch.delenv("ANGEVOICE_ACCESS_KEY")
    install("--write-config", "--patch-compose")
    assert config.read_bytes() == saved
    service = YAML().load(tmp_path / "compose.yml")["services"][SERVER]
    assert len(service["volumes"]) == 5
    assert service["extra_hosts"] == {"storage": "192.0.2.1", "host.docker.internal": "host-gateway"}


@pytest.mark.parametrize("content", ["TTS: {}\nTTS: {}\n", "'manager-api': {url: http://console}\n"])
def test_refuse_ambiguous_or_manager_local_write(install, tmp_path, content):
    conf = tmp_path / "data/.config.yaml"
    conf.write_text(content)
    install("--write-config", "--patch-compose", ok=False)
    assert conf.read_text() == content and not (tmp_path / "angevoice-adapter").exists()


@pytest.mark.parametrize("mode", ["zipvoice", "zipvoice-stream"])
def test_temporary_zipvoice_has_no_saved_profile(install, tmp_path, mode):
    (tmp_path / "ref.wav").write_bytes(b"fixture")
    install("--write-config", "--mode", mode, "--prompt-audio", "./ref.wav", "--prompt-text", "一：\n二。")
    data = YAML().load(tmp_path / "data/.config.yaml")
    conf = data["TTS"][data["selected_module"]["TTS"]]
    assert conf["voice"] == "" and conf["prompt_text"] == "一：\n二。"


@pytest.mark.parametrize("case", ["foreign", "directory", "multiple"])
def test_wrong_or_ambiguous_project_is_not_touched(install, tmp_path, case):
    install("--import-manager", case=case, ok=False)
    assert not (tmp_path / "fixture.sql").exists()
    assert not (tmp_path / "angevoice-adapter").exists()


def test_import_and_default_are_separate_and_have_verified_outcomes(install, tmp_path):
    sql = tmp_path / "fixture.sql"
    install("--import-manager")
    text = sql.read_text()
    assert "START TRANSACTION;" in text and "ROLLBACK" in text and "COMMIT" in text
    assert "UPDATE ai_model_config" not in text and "ON DUPLICATE KEY UPDATE" not in text
    assert "QA-only" not in text and "QA-only" not in (tmp_path / "calls").read_text()
    install("--import-manager", "--set-default")
    assert "UPDATE ai_model_config SET is_default" in sql.read_text()
    for case in ("silent", "failure"):
        result = install("--import-manager", case=case, ok=False)
        assert "已核实智控台" not in result


def test_restart_must_receive_the_python_probe_result(install, tmp_path):
    (tmp_path / "data/.config.yaml").write_text("manager-api: {url: http://console:8002/}\n")
    result = install("--restart")
    assert "可访问 AngeVoice" in result
    assert "/health console" in (tmp_path / "calls").read_text()
    install("--restart", "--import-manager", case="silent-probe", ok=False)
    assert not (tmp_path / "fixture.sql").exists()
