"""Folders of the installed application (outside the repository and OneDrive)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rob_run.storage.database import default_db_path


@dataclass(frozen=True, slots=True)
class AppPaths:
    """Locations below one root folder."""

    root: Path

    @classmethod
    def default(cls) -> AppPaths:
        """Return %LOCALAPPDATA%\\RobRunIntelligence."""
        return cls(default_db_path().parents[1])

    @property
    def database(self) -> Path:
        """SQLite database."""
        return self.root / "data" / "rob_run.db"

    @property
    def backups(self) -> Path:
        """Backup ZIP files."""
        return self.root / "backups"

    @property
    def evidence(self) -> Path:
        """Badge crops."""
        return self.root / "evidence"

    @property
    def logs(self) -> Path:
        """Rotating log files."""
        return self.root / "logs"

    @property
    def settings(self) -> Path:
        """Settings file."""
        return self.root / "settings.json"

    @property
    def lock(self) -> Path:
        """Single-instance lock."""
        return self.root / "instance.lock"

    def create(self) -> None:
        """Create every folder."""
        for folder in (self.database.parent, self.backups, self.evidence, self.logs):
            folder.mkdir(parents=True, exist_ok=True)
