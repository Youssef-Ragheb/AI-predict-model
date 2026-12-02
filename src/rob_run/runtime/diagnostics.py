"""Diagnostics ZIP, made only on request. It holds no images, names, results or private paths."""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import platform
import re
import sqlite3
import zipfile

import rob_run
from rob_run.runtime.paths import AppPaths
from rob_run.storage.integrity import APPEND_ONLY, check_database, schema_version


def redact(text: str, paths: AppPaths) -> str:
    """Remove folder paths, which can contain the user's name."""
    text = text.replace(str(paths.root), "<app>").replace(paths.root.as_posix(), "<app>")
    return re.sub(r"[A-Za-z]:[\\/][^\r\n\"'<>|]*", "<path>", text)


def collect(paths: AppPaths) -> dict[str, object]:
    """Return versions, check results and row counts."""
    info: dict[str, object] = {
        "app_version": rob_run.__version__,
        "python": platform.python_version(),
        "windows": platform.version(),
        "sqlite": sqlite3.sqlite_version,
    }
    if paths.database.exists():
        problems = check_database(paths.database, full=True)
        info["problems"] = [redact(p, paths) for p in problems]
        if not problems:
            info["schema"] = schema_version(paths.database)
            with closing(sqlite3.connect(paths.database)) as con:
                info["rows"] = {
                    t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in (*APPEND_ONLY, "sessions")
                }
        info["database_bytes"] = paths.database.stat().st_size
    info["evidence_files"] = sum(1 for _ in paths.evidence.glob("*.png"))
    info["evidence_bytes"] = sum(f.stat().st_size for f in paths.evidence.glob("*.png"))
    return info


def write_bundle(paths: AppPaths, target: Path) -> Path:
    """Write the diagnostics ZIP."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("diagnostics.json", json.dumps(collect(paths), indent=2))
        for log in sorted(paths.logs.glob("rob_run.log*")):
            archive.writestr(f"logs/{log.name}", redact(log.read_text(encoding="utf-8", errors="replace"), paths))
    return target
