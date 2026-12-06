"""Where the garage data lives, per machine.

The data (vehicle folders with their PDFs and indexes) sits in Dropbox as `Garage_Cedric`; the Dropbox folder is not at
the same place on every machine, so the location is a per-machine setting. Order of precedence: the GARAGE_DATA
environment variable, the settings file of this machine, then the usual Dropbox locations.
"""

import json
import os
import sys
import tomllib
from pathlib import Path

APP_NAME = "Garage"
DATA_FOLDER = "Garage_Cedric"


def config_dir() -> Path:
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / APP_NAME.lower()


def settings_path() -> Path:
    return Path(os.environ.get("GARAGE_SETTINGS") or config_dir() / "settings.toml")


def dropbox_candidates() -> list[Path]:
    """Usual places of the Dropbox folder (macOS File Provider, classic folder, Linux)."""
    home = Path.home()
    roots = sorted((home / "Library" / "CloudStorage").glob("Dropbox*")) if (home / "Library").is_dir() else []
    roots += [home / "Dropbox", *sorted(home.glob("Dropbox (*"))]
    return [r / DATA_FOLDER for r in roots]


def _stored() -> Path | None:
    path = settings_path()
    if not path.is_file():
        return None
    try:
        value = tomllib.loads(path.read_text(encoding="utf-8")).get("data_dir")
    except (OSError, tomllib.TOMLDecodeError):
        return None
    return Path(value).expanduser() if value else None


def data_dir() -> Path | None:
    """The garage data folder, or None while it is not set up (the app then shows its first-run page)."""
    if env := os.environ.get("GARAGE_DATA"):
        return Path(env).expanduser()
    stored = _stored()
    if stored and stored.is_dir():
        return stored
    return next((c for c in dropbox_candidates() if c.is_dir()), None)


def save_data_dir(folder: Path) -> None:
    """Remember the folder for this machine (atomic write; a JSON string is a valid TOML string)."""
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(f"data_dir = {json.dumps(str(folder))}\n", encoding="utf-8")
    tmp.replace(path)
