"""Artifact verification, publishing and native service lifecycle."""

from __future__ import annotations

import hashlib
import plistlib
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from llmops import native
from llmops.catalog import Approval, Artifact, ArtifactFile, load_catalog
from llmops.fetch import VerificationError, publish, verify

CATALOG = Path(__file__).resolve().parents[2] / "models" / "catalog" / "catalog.yaml"
PAYLOAD = b"weights"


class MemoryStore:
    def __init__(self) -> None:
        self.objects: dict[str, str] = {}

    def exists(self, key: str, sha256: str) -> bool:
        return self.objects.get(key) == sha256

    def put(self, key: str, path: Path, sha256: str) -> None:
        self.objects[key] = sha256


def _artifact(sha256: str = hashlib.sha256(PAYLOAD).hexdigest()) -> Artifact:
    return Artifact(
        id="m", format="gguf", repo="org/m", revision="abc", license="Apache-2.0",
        base_model="org/base", approval=Approval.APPROVED,
        files=(ArtifactFile("w.gguf", len(PAYLOAD), sha256),),
    )  # fmt: skip


def _write(cache: Path, content: bytes = PAYLOAD) -> Path:
    directory = cache / "m"
    directory.mkdir(parents=True)
    (directory / "w.gguf").write_bytes(content)
    return directory


def test_tampered_file_is_rejected(tmp_path: Path) -> None:
    directory = _write(tmp_path, b"WEIGHTS")
    with pytest.raises(VerificationError, match="sha256"):
        verify(_artifact(), directory)


def test_publish_is_idempotent(tmp_path: Path) -> None:
    _write(tmp_path)
    store = MemoryStore()
    assert publish(_artifact(), tmp_path, store) == 1
    assert publish(_artifact(), tmp_path, store) == 0
    assert list(store.objects) == ["m/abc/w.gguf"]


def _paths(tmp_path: Path) -> native.NativePaths:
    paths = native.NativePaths(tmp_path / "repo", tmp_path / "home", tmp_path / "agents")
    paths.source_api_key.parent.mkdir(parents=True)
    paths.source_api_key.write_text("sk-canary-0f3a")
    return paths


def test_native_servers_bind_loopback_only(tmp_path: Path) -> None:
    catalog = load_catalog(CATALOG)
    paths = _paths(tmp_path)
    for d in (d for d in catalog.deployments.values() if d.runtime.is_native):
        args = plistlib.loads(native.plist_document(catalog, d, paths))["ProgramArguments"]
        assert args[args.index("--host") + 1] == "127.0.0.1"
        assert "sk-canary-0f3a" not in " ".join(args)


def test_up_installs_agents_and_down_removes_them(tmp_path: Path) -> None:
    calls: list[Sequence[str]] = []

    def run(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        code = 113 if command[1] == "print" else 0  # 113: launchd does not know it
        return subprocess.CompletedProcess(command, code, "", "")

    paths = _paths(tmp_path)
    native.up(load_catalog(CATALOG), "local-full", paths, run)
    agents = sorted(p.name for p in paths.agents.iterdir())
    assert agents == [
        "io.llmops.chat-default-metal-v1.plist",
        "io.llmops.chat-pro-v1.plist",
        "io.llmops.gpu-exporter.plist",
    ]
    exporter = plistlib.loads((paths.agents / agents[-1]).read_bytes())["ProgramArguments"]
    assert exporter[1:] == [str(paths.home / "bin" / "gpu_exporter.py"), "18083"]
    assert paths.api_key_file.stat().st_mode & 0o077 == 0
    native.down(paths, run)
    assert list(paths.agents.iterdir()) == []


def test_native_home_refuses_protected_folders(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLMOPS_NATIVE_HOME", str(Path.home() / "Documents" / "x"))
    with pytest.raises(native.NativeError, match="privacy"):
        native.native_home()


def test_restart_waits_until_launchd_has_unloaded_the_service(tmp_path: Path) -> None:
    calls: list[str] = []
    still_loaded = iter([0, 0, 113])  # "print" succeeds while the service exists

    def run(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        verb = command[1]
        calls.append(verb)
        code = next(still_loaded) if verb == "print" else 0
        return subprocess.CompletedProcess(list(command), code, "", "")

    native._unload("gui/501/io.llmops.x", run)

    assert calls == ["bootout", "print", "print", "print"]
