"""Run Metal-accelerated inference servers on macOS as launchd user agents.

Servers bind to loopback only. The Colima VM reaches them through the Lima host
gateway, and Kubernetes NetworkPolicy restricts which pods may use that path.
"""

from __future__ import annotations

import json
import logging
import os
import plistlib
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from llmops import gpu_exporter
from llmops.catalog import Catalog, Deployment, Runtime
from llmops.fetch import artifact_dir
from llmops.render import llama_args

logger = logging.getLogger(__name__)

GPU_EXPORTER = "gpu-exporter"
GPU_EXPORTER_PORT = 18083
LABEL_PREFIX = "io.llmops."
_PROTECTED = ("Documents", "Desktop", "Downloads")
_UNLOAD_ATTEMPTS = 150
_UNLOAD_INTERVAL_S = 0.2
Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


class NativeError(RuntimeError):
    """A native inference server could not be managed."""


def _run(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, check=False)


def native_home() -> Path:
    """Directory for model cache, venv and logs of the native servers.

    Raises:
        NativeError: if it lies in a folder launchd agents cannot read.
    """
    home = Path(os.environ.get("LLMOPS_NATIVE_HOME") or Path.home() / ".llmops").resolve()
    if any(home.is_relative_to(Path.home() / name) for name in _PROTECTED):
        raise NativeError(f"{home} is protected by macOS privacy controls; choose another path")
    return home


@dataclass(frozen=True)
class NativePaths:
    root: Path
    """Repository root (source of the generated API key)."""
    home: Path
    """Runtime directory readable by launchd agents; see :func:`native_home`."""
    agents: Path

    @property
    def cache(self) -> Path:
        return self.home / "models"

    @property
    def logs(self) -> Path:
        return self.home / "logs"

    @property
    def venv(self) -> Path:
        return self.home / "venv"

    @property
    def source_api_key(self) -> Path:
        return self.root / ".secrets" / "inference-api-key"

    @property
    def api_key_file(self) -> Path:
        return self.home / "secrets" / "inference-api-key"

    def plist(self, deployment: str) -> Path:
        return self.agents / f"{LABEL_PREFIX}{deployment}.plist"


def program_arguments(catalog: Catalog, deployment: Deployment, paths: NativePaths) -> list[str]:
    """The command line for one native deployment."""
    artifact = catalog.artifacts[deployment.artifact]
    model_dir = artifact_dir(paths.cache, artifact)
    if deployment.runtime is Runtime.LLAMACPP_METAL:
        binary = shutil.which("llama-server") or "/opt/homebrew/bin/llama-server"
        return [
            binary,
            "--host", "127.0.0.1",
            "--port", str(deployment.port),
            "--n-gpu-layers", "99",
            "--api-key-file", str(paths.api_key_file),
            "--offline",
            *llama_args(deployment, artifact, str(model_dir), threads=None),
        ]  # fmt: skip
    if deployment.runtime is Runtime.MLX:
        return [
            str(paths.venv / "bin" / "mlx_lm.server"),
            "--model", str(model_dir),
            "--host", "127.0.0.1",
            "--port", str(deployment.port),
            "--chat-template-args", json.dumps({"enable_thinking": deployment.thinking}),
            "--decode-concurrency", str(deployment.parallel),
            "--prompt-concurrency", str(deployment.parallel),
            "--prompt-cache-bytes", str(deployment.prompt_cache_mib * 1024 * 1024),
            "--log-level", "INFO",  # DEBUG would write request bodies to the log
        ]  # fmt: skip
    raise NativeError(f"{deployment.name} is not a native runtime")


def plist_document(catalog: Catalog, deployment: Deployment, paths: NativePaths) -> bytes:
    log_file = str(paths.logs / f"{deployment.name}.log")
    return plistlib.dumps(
        {
            "Label": f"{LABEL_PREFIX}{deployment.name}",
            "ProgramArguments": program_arguments(catalog, deployment, paths),
            "RunAtLoad": True,
            "KeepAlive": True,
            "ThrottleInterval": 5,
            "ProcessType": "Interactive",
            "StandardOutPath": log_file,
            "StandardErrorPath": log_file,
            "EnvironmentVariables": {"HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1"},
        }
    )


def _native(catalog: Catalog, profile: str) -> list[Deployment]:
    return [d for d in catalog.deployments_for(profile) if d.runtime.is_native]


def _unload(service: str, run: Runner) -> None:
    """Remove a service and wait until launchd has forgotten it.

    ``bootout`` returns before the process has exited, and a ``bootstrap`` that
    follows immediately fails with "Input/output error".

    Raises:
        NativeError: if the service is still loaded after about 30 seconds.
    """
    run(["launchctl", "bootout", service])
    for _ in range(_UNLOAD_ATTEMPTS):
        if run(["launchctl", "print", service]).returncode != 0:
            return
        time.sleep(_UNLOAD_INTERVAL_S)
    raise NativeError(f"{service} did not unload")


def _start(name: str, document: bytes, paths: NativePaths, run: Runner) -> None:
    """(Re)load one launchd agent."""
    domain = f"gui/{os.getuid()}"
    plist = paths.plist(name)
    _unload(f"{domain}/{LABEL_PREFIX}{name}", run)
    plist.write_bytes(document)
    result = run(["launchctl", "bootstrap", domain, str(plist)])
    if result.returncode != 0:
        raise NativeError(f"cannot start {name}: {result.stderr.strip()}")


def _start_gpu_exporter(paths: NativePaths, run: Runner) -> None:
    """Install the GPU metrics agent next to the model servers it measures."""
    # copied out of the repository: launchd may not read folders such as Documents
    script = paths.home / "bin" / "gpu_exporter.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_bytes(Path(gpu_exporter.__file__).read_bytes())
    log_file = str(paths.logs / f"{GPU_EXPORTER}.log")
    document = plistlib.dumps(
        {
            "Label": f"{LABEL_PREFIX}{GPU_EXPORTER}",
            "ProgramArguments": [
                str(paths.venv / "bin" / "python"), str(script), str(GPU_EXPORTER_PORT)
            ],
            "RunAtLoad": True,
            "KeepAlive": True,
            "StandardOutPath": log_file,
            "StandardErrorPath": log_file,
        }
    )  # fmt: skip
    _start(GPU_EXPORTER, document, paths, run)
    logger.info("started %s on 127.0.0.1:%s", GPU_EXPORTER, GPU_EXPORTER_PORT)


def up(catalog: Catalog, profile: str, paths: NativePaths, run: Runner = _run) -> None:
    """Install and start every native server of ``profile`` (idempotent)."""
    if not paths.source_api_key.is_file():
        raise NativeError(f"missing {paths.source_api_key}; run 'make secrets' first")
    _install_api_key(paths)
    paths.logs.mkdir(parents=True, exist_ok=True)
    paths.agents.mkdir(parents=True, exist_ok=True)
    for deployment in _native(catalog, profile):
        _start(deployment.name, plist_document(catalog, deployment, paths), paths, run)
        logger.info("started %s on 127.0.0.1:%s", deployment.name, deployment.port)
    if _native(catalog, profile):
        _start_gpu_exporter(paths, run)


def _install_api_key(paths: NativePaths) -> None:
    paths.api_key_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    paths.api_key_file.touch(mode=0o600, exist_ok=True)
    paths.api_key_file.write_bytes(paths.source_api_key.read_bytes())


def down(paths: NativePaths, run: Runner = _run) -> None:
    """Stop and uninstall every agent this project installed."""
    domain = f"gui/{os.getuid()}"
    for plist in sorted(paths.agents.glob(f"{LABEL_PREFIX}*.plist")):
        label = plist.stem
        _unload(f"{domain}/{label}", run)
        plist.unlink()
        logger.info("stopped %s", label.removeprefix(LABEL_PREFIX))
