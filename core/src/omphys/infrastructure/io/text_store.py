"""``TextStore`` adapter: whole-file reads and atomic replacements."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from omphys.application.ports.documents import DocumentError


class FileTextStore:
    """Read and replace UTF-8 files; line ends and a byte order mark stay in the text."""

    def read(self, path: Path) -> str:
        """Read a file.

        Raises
        ------
        DocumentError
            If it cannot be read or is not UTF-8.
        """
        try:
            return path.read_bytes().decode("utf-8")
        except OSError as error:
            raise DocumentError(
                f"cannot read file: {error.strerror or error}", str(path)
            ) from error
        except UnicodeDecodeError as error:
            raise DocumentError(f"not a UTF-8 file: {error}", str(path)) from error

    def write(self, path: Path, text: str, backup: Path | None = None) -> None:
        """Write a file through a temporary one beside it, so it is whole or unchanged.

        Raises
        ------
        DocumentError
            If ``backup`` exists or something cannot be written; ``path`` is unchanged.
        """
        target = path.resolve()  # a link stays a link
        temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        saved = False
        try:
            with temporary.open("xb") as stream:
                stream.write(text.encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            if target.exists():
                shutil.copymode(target, temporary)
            if backup is not None:
                with backup.open("xb") as copy:  # never over an existing file
                    saved = True
                    copy.write(target.read_bytes())
                shutil.copystat(target, backup)
            temporary.replace(target)
        except OSError as error:
            temporary.unlink(missing_ok=True)
            if backup is not None and saved:
                backup.unlink(missing_ok=True)
            elif backup is not None and isinstance(error, FileExistsError):
                msg = (
                    f"the backup {backup} exists already and is not overwritten: move it away, "
                    "or use --no-backup"
                )
                raise DocumentError(msg, str(path)) from error
            raise DocumentError(
                f"cannot write {path}: {error.strerror or error}", str(path)
            ) from error
