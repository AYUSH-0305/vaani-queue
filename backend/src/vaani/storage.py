"""Audio files on disk, named by their content hash."""

import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

_CHUNK = 1024 * 1024


class FileTooLargeError(Exception):
    pass


@dataclass(frozen=True)
class IncomingFile:
    path: Path
    sha256: str
    size_bytes: int


class AudioStore:
    def __init__(self, root: Path) -> None:
        self._root = root
        self._incoming = root / "incoming"
        self._incoming.mkdir(parents=True, exist_ok=True)

    def path_for(self, sha256: str) -> Path:
        return self._root / sha256[:2] / sha256

    def receive(self, source: BinaryIO, max_bytes: int) -> IncomingFile:
        path = self._incoming / uuid.uuid4().hex
        digest = hashlib.sha256()
        size = 0
        try:
            with path.open("wb") as target:
                while chunk := source.read(_CHUNK):
                    size += len(chunk)
                    if size > max_bytes:
                        raise FileTooLargeError
                    digest.update(chunk)
                    target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return IncomingFile(path, digest.hexdigest(), size)

    def keep(self, incoming: IncomingFile) -> None:
        """Move the file into place before the job row exists.

        A crash in between leaves an unused file, never a job without its audio.
        """
        target = self.path_for(incoming.sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        # A copy of the wrong size is damaged; uploading the file again repairs it.
        if target.exists() and target.stat().st_size == incoming.size_bytes:
            incoming.path.unlink(missing_ok=True)
            return
        incoming.path.replace(target)
        # Without this a power cut could undo the rename after the job was accepted.
        for folder in (target.parent, self._root):
            _sync_folder(folder)

    def discard(self, incoming: IncomingFile) -> None:
        incoming.path.unlink(missing_ok=True)


def _sync_folder(folder: Path) -> None:
    if os.name != "posix":  # Windows cannot open a folder to sync it.
        return
    handle = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)
