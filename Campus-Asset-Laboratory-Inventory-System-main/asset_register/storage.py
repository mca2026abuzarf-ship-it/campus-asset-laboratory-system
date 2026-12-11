"""JSON persistence. Knows about files and bytes, nothing about menus or business rules.

Controls implemented (see README, "Is JSON tamper-proof?"):
  * atomic-ish save: write temp file in the SAME directory, flush + fsync, os.replace
  * one rolling backup (<file>.bak) of the last good version
  * SHA-256 sidecar (<file>.sha256) so *accidental* edits/corruption are detected
  * append-only audit log (<file>.audit.log, one JSON object per line)
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Tuple

from .models import StorageError

SCHEMA_VERSION = 1


def empty_document() -> dict:
    return {"schema_version": SCHEMA_VERSION, "assets": [], "transactions": []}


class JsonStorage:
    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        self.backup_path = self.path.with_name(self.path.name + ".bak")
        self.checksum_path = self.path.with_name(self.path.name + ".sha256")
        self.audit_path = self.path.with_name(self.path.name + ".audit.log")
        self.warnings: List[str] = []          # non-fatal findings from the last load()

    # ------------------------------------------------------------------ load
    def load(self) -> dict:
        """Return the document. Missing/empty file -> fresh valid structure.
        Malformed/unreadable file -> StorageError (and the file is left untouched)."""
        self.warnings = []
        if not self.path.exists():
            doc = empty_document()
            self.save(doc)                      # create with a valid initial structure
            self.warnings.append(f"{self.path.name} did not exist; created a new empty register.")
            return doc

        try:
            raw = self.path.read_bytes()
        except OSError as exc:
            raise StorageError(f"Cannot read {self.path}: {exc.strerror or exc}") from exc

        if not raw.strip():
            # Nothing to lose in an empty file, so re-initialise it.
            doc = empty_document()
            self.save(doc)
            self.warnings.append(f"{self.path.name} was empty; re-initialised with a valid structure.")
            return doc

        try:
            doc = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StorageError(
                f"{self.path} is not valid JSON ({exc}). Nothing was overwritten. "
                f"Fix the file by hand or restore {self.backup_path.name}."
            ) from exc

        self._check_structure(doc)
        self._check_checksum(raw)
        return doc

    @staticmethod
    def _check_structure(doc: object) -> None:
        if not isinstance(doc, dict):
            raise StorageError("Top-level JSON value must be an object.")
        for key in ("assets", "transactions"):
            if not isinstance(doc.get(key), list):
                raise StorageError(f"Register file has no valid {key!r} list.")

    def _check_checksum(self, raw: bytes) -> None:
        if not self.checksum_path.exists():
            return
        try:
            expected = self.checksum_path.read_text(encoding="utf-8").strip()
        except OSError:
            return
        if expected != hashlib.sha256(raw).hexdigest():
            self.warnings.append(
                "INTEGRITY WARNING: file contents do not match the stored SHA-256. "
                "It was edited outside this program (or corrupted). Compare with the .bak file."
            )

    # ------------------------------------------------------------------ save
    def save(self, doc: dict) -> None:
        data = json.dumps(doc, indent=2, ensure_ascii=False).encode("utf-8")
        directory = self.path.parent if str(self.path.parent) else Path(".")
        tmp_name = None
        try:
            directory.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=directory, prefix=self.path.name + ".", suffix=".tmp")
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())           # bytes are on disk before we swap names
            if self.path.exists():
                shutil.copy2(self.path, self.backup_path)
            os.replace(tmp_name, self.path)     # same directory => same filesystem
            tmp_name = None
            self._fsync_directory(directory)
            self.checksum_path.write_text(hashlib.sha256(data).hexdigest() + "\n", encoding="utf-8")
        except OSError as exc:
            raise StorageError(f"Cannot write {self.path}: {exc.strerror or exc}") from exc
        finally:
            if tmp_name and os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    @staticmethod
    def _fsync_directory(directory: Path) -> None:
        """Persist the rename itself (POSIX). Silently skipped where unsupported (e.g. Windows)."""
        try:
            fd = os.open(directory, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)

    # ----------------------------------------------------------------- audit
    def audit(self, action: str, asset_id: str, detail: str = "", actor: str = "unknown") -> None:
        """Best-effort append-only log; a failure here must never block the real operation."""
        entry = {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "actor": actor, "action": action, "asset_id": asset_id, "detail": detail,
        }
        try:
            with open(self.audit_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            self.warnings.append("Could not append to the audit log.")
