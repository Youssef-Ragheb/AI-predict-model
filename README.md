# ROB RUN Intelligence

External, read-only desktop statistical intelligence and evaluation application for roulette.

## Environment Setup (Windows 10, Python 3.13, `uv`)

To avoid OneDrive sync locks and conserve `C:` drive space, place the `uv` virtual environment and cache on `M:` (outside OneDrive):

```powershell
$env:UV_CACHE_DIR = "M:\uv-cache"
$env:UV_PROJECT_ENVIRONMENT = "M:\venvs\rob-run-intelligence"
uv sync --python 3.13
uv run pytest
```

Runtime SQLite databases default to `%LOCALAPPDATA%\RobRunIntelligence\data\rob_run.db`.
