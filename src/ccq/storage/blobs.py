"""Content-addressed blob store on the local filesystem.

Design 6.3 asks for hash-based keys so identical re-uploads do not duplicate
storage; 6.5 notes the same property lets a resubmitted creative skip
reprocessing entirely. Both fall out of addressing by sha256.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from ccq import config


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def path_for(content_sha256: str, ext: str) -> Path:
    return (
        config.BLOB_DIR
        / content_sha256[:2]
        / content_sha256[2:4]
        / f"{content_sha256}.{ext}"
    )


def promote(temp_path: Path, ext: str) -> tuple[str, Path]:
    """Move a validated temp file into the blob store. Returns (sha256, path).

    If the blob already exists the temp file is discarded rather than rewritten -
    same bytes, same address.
    """
    content_sha256 = sha256_file(temp_path)
    destination = path_for(content_sha256, ext)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        temp_path.unlink(missing_ok=True)
    else:
        shutil.move(str(temp_path), str(destination))
    return content_sha256, destination
