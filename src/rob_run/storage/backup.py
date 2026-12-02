"""Verified backups and safe restore (decision R21).

A backup is a ZIP with the database, the evidence crops and a manifest. Trained artifacts are
inside the database.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile

import rob_run
from rob_run.storage.database import DatabaseConfig, backup_sqlite_db, run_migrations
from rob_run.storage.integrity import HEAD, check_database, schema_version

DATABASE = "database.db"
MANIFEST = "manifest.json"
EVIDENCE = "evidence/"
KEEP_AUTOMATIC = 14


class RestoreRefused(ValueError):
    """Raised when a backup cannot be restored; the current database is untouched."""


@dataclass(frozen=True, slots=True)
class BackupInfo:
    """One backup file."""

    path: Path
    kind: str
    created_at: datetime
    schema: str


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def create_backup(db_path: Path, backups: Path, *, kind: str, evidence: Path | None = None) -> BackupInfo:
    """Create and verify a backup. `kind` is 'auto', 'manual' or 'safety'."""
    if kind not in {"auto", "manual", "safety"}:
        raise ValueError(f"Unknown backup kind '{kind}'.")
    if not db_path.exists():
        raise FileNotFoundError(f"Database does not exist: {db_path}")
    backups.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    name = f"robrun-{now:%Y%m%dT%H%M%S%f}-{kind}.zip"
    with tempfile.TemporaryDirectory(dir=backups, prefix="tmp-") as tmp:
        copy = Path(tmp) / DATABASE
        backup_sqlite_db(db_path, copy)
        problems = check_database(copy, full=True)
        if problems:
            raise RuntimeError("The backup did not verify: " + "; ".join(problems))
        schema = schema_version(copy) or ""
        manifest = {
            "kind": kind,
            "created_at": now.isoformat(),
            "schema": schema,
            "app_version": rob_run.__version__,
            "database_sha256": _sha256(copy),
        }
        partial = Path(tmp) / name
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            archive.write(copy, DATABASE)
            if evidence is not None and evidence.exists():
                for file in sorted(evidence.glob("*.png")):
                    archive.write(file, EVIDENCE + file.name, zipfile.ZIP_STORED)
            archive.writestr(MANIFEST, json.dumps(manifest, indent=2))
        os.replace(partial, backups / name)
    if kind == "auto":
        for old in [b for b in list_backups(backups) if b.kind == "auto"][KEEP_AUTOMATIC:]:
            old.path.unlink()
    return BackupInfo(backups / name, kind, now, schema)


def list_backups(backups: Path) -> list[BackupInfo]:
    """Return readable backups, newest first."""
    result = []
    for path in backups.glob("robrun-*.zip"):
        try:
            with zipfile.ZipFile(path) as archive:
                data = json.loads(archive.read(MANIFEST))
            result.append(
                BackupInfo(path, data["kind"], datetime.fromisoformat(data["created_at"]), data["schema"])
            )
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            continue
    return sorted(result, key=lambda b: b.created_at, reverse=True)


def auto_backup_due(backups: Path, now: datetime | None = None) -> bool:
    """Return whether the last automatic backup is a day old (or lies in the future)."""
    now = now or datetime.now(timezone.utc)
    last = next((b for b in list_backups(backups) if b.kind == "auto"), None)
    return last is None or not 0 <= (now - last.created_at).total_seconds() < 86_400


def _extract(archive_path: Path, target: Path) -> None:
    try:
        with zipfile.ZipFile(archive_path) as archive:
            names = archive.namelist()
            if DATABASE not in names or MANIFEST not in names:
                raise RestoreRefused("This file is not a ROB RUN backup.")
            for name in names:
                if name in (DATABASE, MANIFEST):
                    continue
                inner = name.removeprefix(EVIDENCE)
                if not name.startswith(EVIDENCE) or inner != Path(inner).name or not inner.endswith(".png") or ":" in inner:
                    raise RestoreRefused(f"The backup contains an unexpected file: {name}")
            manifest = json.loads(archive.read(MANIFEST))
            with archive.open(DATABASE) as src, (target / DATABASE).open("wb") as dst:
                shutil.copyfileobj(src, dst)
            (target / "evidence").mkdir()
            for name in names:
                if name.startswith(EVIDENCE):
                    (target / "evidence" / Path(name).name).write_bytes(archive.read(name))
    except (OSError, zipfile.BadZipFile, ValueError, EOFError) as exc:
        if isinstance(exc, RestoreRefused):
            raise
        raise RestoreRefused(f"The backup cannot be read: {exc}") from exc
    if manifest.get("database_sha256") != _sha256(target / DATABASE):
        raise RestoreRefused("The backup's database does not match its recorded hash.")


def restore_backup(archive_path: Path, db_path: Path, backups: Path, *, evidence: Path) -> Path | None:
    """Replace the database with a backup. Close every connection first.

    The backup is verified and upgraded in a separate folder. The current database is backed up
    and only then swapped; any failure puts it back. Returns the folder that keeps a damaged
    database, if the current one could not be backed up.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=db_path.parent, prefix="restore-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        _extract(archive_path, work)
        new = work / DATABASE
        problems = check_database(new, full=True)
        if problems:
            raise RestoreRefused("The backup is not usable: " + "; ".join(problems))
        if schema_version(new) != HEAD:
            run_migrations(DatabaseConfig.for_sqlite_path(new))
            problems = check_database(new, full=True)
            if problems:
                raise RestoreRefused("The backup could not be upgraded: " + "; ".join(problems))
        with closing(sqlite3.connect(new)) as con:  # everything into the one file that is swapped
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        kept: Path | None = None
        if db_path.exists():
            if check_database(db_path, full=True):
                kept = db_path.parent / f"damaged-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}"
            else:
                create_backup(db_path, backups, kind="safety", evidence=evidence)
        old = kept or work / "old"
        old.mkdir()
        files = [db_path, *(db_path.with_name(db_path.name + s) for s in ("-wal", "-shm"))]
        moved: list[tuple[Path, Path]] = []
        try:
            for file in files:
                if file.exists():
                    os.replace(file, old / file.name)
                    moved.append((old / file.name, file))
            os.replace(new, db_path)
            if check_database(db_path):
                raise RestoreRefused("The restored database did not verify.")
            evidence.mkdir(parents=True, exist_ok=True)
            for crop in (work / "evidence").iterdir():
                if not (evidence / crop.name).exists():
                    shutil.copyfile(crop, evidence / crop.name)
        except BaseException:
            for file in files:  # the new database must leave nothing that mixes with the old one
                file.unlink(missing_ok=True)
            for saved, original in moved:
                os.replace(saved, original)
            if kept is not None:
                kept.rmdir()
            raise
        return kept

