# SPDX-License-Identifier: Apache-2.0
"""Loader library for OpinioBench splits.

>>> from opiniobench.loader import load_tasks
>>> public = load_tasks("public")
>>> test = load_tasks("test", passphrase="...")  # decrypts the private archive if needed
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Iterator
from pathlib import Path

from opiniobench import config
from opiniobench.config import settings
from opiniobench.tasks.schema import Task


class LoaderError(RuntimeError):
    pass


def _iter_file(path: Path) -> Iterator[Task]:
    with path.open() as fh:
        header = json.loads(fh.readline())
        if not header.get("_header") or header.get("canary") != settings().canary:
            raise LoaderError(f"{path}: missing or wrong canary header")
        for line in fh:
            if line.strip():
                yield Task.model_validate_json(line)


def current_version() -> str:
    """Dataset version of the local build (read from the public split header)."""
    pub = config.PUBLIC_DIR / "opiniobench_public.jsonl"
    if pub.exists():
        with pub.open() as fh:
            return str(json.loads(fh.readline()).get("dataset_version"))
    return settings().dataset_version


def _checksum_ok(path: Path, split: str) -> bool:
    from opiniobench.packaging import sha256_file

    manifest = config.RELEASES_DIR / f"v{current_version()}" / "MANIFEST.json"
    if not manifest.exists():
        return True
    files = json.loads(manifest.read_text())["files"]
    want = next((v for k, v in files.items() if f"opiniobench_{split}.jsonl" in k), None)
    return want is None or want == sha256_file(path)


def split_path(split: str) -> Path:
    if split == "public":
        return config.PUBLIC_DIR / "opiniobench_public.jsonl"
    if split in ("validation", "test"):
        return config.PRIVATE_DIR / f"opiniobench_{split}.jsonl"
    raise LoaderError(f"unknown split {split!r}")


def load_tasks(split: str = "public", *, path: Path | None = None,
               passphrase: str | None = None, verify_checksum: bool = True) -> list[Task]:
    p = path or split_path(split)
    if not p.exists() and split in ("validation", "test"):
        from opiniobench.packaging import decrypt_archive
        from opiniobench.packaging import passphrase as stored_passphrase

        if passphrase is None:
            try:  # $OPINIOBENCH_PASSPHRASE or the local key file
                passphrase = stored_passphrase(create=False)
            except RuntimeError as e:
                raise LoaderError(f"{p} not present and no passphrase available: pass "
                                  "passphrase= or set $OPINIOBENCH_PASSPHRASE") from e

        v = current_version()
        archive = config.RELEASES_DIR / f"v{v}" / f"opiniobench_private_v{v}.tar.gz.enc"
        with tempfile.TemporaryDirectory() as tmp:
            decrypt_archive(archive, Path(tmp), passphrase)
            q = Path(tmp) / p.name
            if verify_checksum and not _checksum_ok(q, split):
                raise LoaderError("checksum mismatch")
            return list(_iter_file(q))
    if not p.exists():
        raise LoaderError(f"{p} not found; run `ob split`")
    if verify_checksum and path is None and not _checksum_ok(p, split):
        raise LoaderError(f"checksum mismatch for {p}")
    return list(_iter_file(p))


def contains_canary(text: str) -> bool:
    """True if text (e.g. a model's output or a corpus document) contains the canary GUID."""
    guid = settings().canary.split("GUID", 1)[-1].split(".")[0].strip()
    return guid in text
