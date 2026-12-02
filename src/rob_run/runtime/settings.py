"""User settings, stored as JSON and written atomically."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Settings(BaseModel):
    """Preferences only. Capture permission is recorded in the ledger, never here."""

    model_config = ConfigDict(extra="ignore")

    user_name: str = Field(default="user", min_length=1, max_length=64)
    default_game: str = Field(default="Unspecified", min_length=1, max_length=128)
    high_contrast: bool = False
    rolling_window: int = Field(default=100, ge=10, le=5000)
    fdr_method: str = Field(default="by", pattern="^(by|bh)$")
    auto_generate: bool = False
    toggle_key: bool = True  # Insert shows and hides the window


def load_settings(path: Path) -> tuple[Settings, str | None]:
    """Return settings and, if the file was unusable, a message (defaults are then used)."""
    if not path.exists():
        return Settings(), None
    try:
        return Settings.model_validate_json(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError, ValidationError) as exc:
        return Settings(), f"Settings could not be read, defaults are used: {type(exc).__name__}"


def save_settings(path: Path, settings: Settings) -> None:
    """Write settings so that a crash leaves either the old or the new file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".tmp")
    with partial.open("w", encoding="utf-8") as handle:
        handle.write(settings.model_dump_json(indent=2))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(partial, path)
