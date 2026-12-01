"""Resolve the four primary databases without committing machine-specific paths."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATABASES = (
    "db/sdvx-patterns.sqlite",
    "search_index/index.sqlite",
    "pattern_taxonomy/catalog.sqlite",
    "corpus/corpus.sqlite",
)


def database_path(path, root=None):
    root = Path(root or ROOT).resolve()
    path = Path(path).resolve()
    try:
        relative = path.relative_to(root).as_posix()
    except ValueError:
        return path
    if relative not in DATABASES:
        return path
    location = os.environ.get("SDVX_DATABASE_ROOT")
    config = root / "database-paths.local.json"
    if not location and config.exists():
        location = json.loads(config.read_text(encoding="utf-8"))["database_root"]
    if not location:
        return path
    base = Path(location).expanduser()
    if not base.is_absolute():
        base = root / base
    return (base / relative).resolve()


def is_network_path(path):
    return str(path).startswith(("\\\\", "//"))


def sqlite_uri(path):
    """Use an empty URI authority so SQLite accepts Windows UNC paths."""
    uri = Path(path).resolve().as_uri()
    if uri.startswith("file://") and not uri.startswith("file:///"):
        uri = "file:////" + uri[len("file://"):]
    return uri + "?mode=ro"
