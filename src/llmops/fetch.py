"""Download catalog artifacts, verify them, and publish them to object storage.

Downloads are pinned to a repository revision and every weight file is checked
against the SHA-256 recorded in the catalog before it is used or published.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any, Protocol

from llmops.catalog import Artifact

logger = logging.getLogger(__name__)

_CHUNK = 8 * 1024 * 1024


class VerificationError(RuntimeError):
    """A downloaded file does not match the catalog."""


class ObjectStore(Protocol):
    def exists(self, key: str, sha256: str) -> bool: ...

    def put(self, key: str, path: Path, sha256: str) -> None: ...


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def artifact_dir(cache: Path, artifact: Artifact) -> Path:
    return cache / artifact.id


def download(artifact: Artifact, cache: Path) -> Path:
    """Fetch the artifact at its pinned revision (resumable) and verify it."""
    from huggingface_hub import snapshot_download

    target = artifact_dir(cache, artifact)
    snapshot_download(
        repo_id=artifact.repo,
        revision=artifact.revision,
        allow_patterns=list(artifact.all_paths),
        local_dir=target,
    )
    verify(artifact, target)
    return target


def verify(artifact: Artifact, directory: Path) -> None:
    """Check presence, size and SHA-256 of the artifact's files.

    Raises:
        VerificationError: on the first mismatch.
    """
    for entry in artifact.files:
        path = directory / entry.path
        if not path.is_file():
            raise VerificationError(f"{artifact.id}: missing {entry.path}")
        if path.stat().st_size != entry.size:
            raise VerificationError(f"{artifact.id}: size mismatch for {entry.path}")
        if sha256_of(path) != entry.sha256:
            raise VerificationError(f"{artifact.id}: sha256 mismatch for {entry.path}")
        logger.info("verified %s/%s", artifact.id, entry.path)
    for name in artifact.extra_paths:
        if not (directory / name).is_file():
            raise VerificationError(f"{artifact.id}: missing {name}")


def publish(artifact: Artifact, cache: Path, store: ObjectStore) -> int:
    """Upload verified weight files that the store does not already hold.

    Returns:
        The number of objects uploaded.
    """
    directory = artifact_dir(cache, artifact)
    uploaded = 0
    for entry in artifact.files:
        key = f"{artifact.storage_prefix}/{entry.path}"
        if store.exists(key, entry.sha256):
            logger.info("already published %s", key)
            continue
        store.put(key, directory / entry.path, entry.sha256)
        logger.info("published %s", key)
        uploaded += 1
    return uploaded


class S3Store:
    """S3-compatible object store. The client is injected for testability."""

    def __init__(self, client: Any, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    def ensure_bucket(self) -> None:
        existing = {b["Name"] for b in self._client.list_buckets().get("Buckets", [])}
        if self._bucket not in existing:
            self._client.create_bucket(Bucket=self._bucket)

    def exists(self, key: str, sha256: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            head = self._client.head_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise
        return bool(head.get("Metadata", {}).get("sha256") == sha256)

    def put(self, key: str, path: Path, sha256: str) -> None:
        self._client.upload_file(
            str(path), self._bucket, key, ExtraArgs={"Metadata": {"sha256": sha256}}
        )
