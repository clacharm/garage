import importlib.util
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from garage import __version__

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sync_version", REPO / "scripts" / "sync_version.py")
sync_version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync_version)


def test_every_file_carries_the_version_of_pyproject():
    assert tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["version"] == __version__
    assert tomllib.loads((REPO / "desktop/src-tauri/Cargo.toml").read_text())["package"]["version"] == __version__
    assert json.loads((REPO / "desktop/src-tauri/tauri.conf.json").read_text())["version"] == __version__
    assert json.loads((REPO / "desktop/package.json").read_text())["version"] == __version__
    check = subprocess.run(
        [sys.executable, REPO / "scripts/sync_version.py", "--check"], capture_output=True, text=True, check=False
    )
    assert check.returncode == 0, check.stdout + check.stderr


def test_sync_copies_the_version_of_pyproject_everywhere(tmp_path):
    for rel in ["pyproject.toml", *sync_version.TARGETS]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / rel, tmp_path / rel)
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace(f'version = "{__version__}"', 'version = "9.8.7"', 1))
    assert sorted(sync_version.sync(tmp_path, check=True)) == sorted(sync_version.TARGETS)
    assert (tmp_path / "src/garage/__init__.py").read_text().count('"9.8.7"') == 0  # --check writes nothing
    sync_version.sync(tmp_path)
    assert sync_version.sync(tmp_path, check=True) == []
    assert '__version__ = "9.8.7"' in (tmp_path / "src/garage/__init__.py").read_text()
    assert json.loads((tmp_path / "desktop/package-lock.json").read_text())["packages"][""]["version"] == "9.8.7"
    assert 'name = "garage-desktop"\nversion = "9.8.7"' in (tmp_path / "desktop/src-tauri/Cargo.lock").read_text()
    assert 'name = "garage"\nversion = "9.8.7"' in (tmp_path / "uv.lock").read_text()


def test_changelog_has_the_current_version():
    assert f"## [{__version__}]" in (REPO / "CHANGELOG.md").read_text()


def test_footer_shows_the_version(client):
    assert f"Garage {__version__}" in client.get("/").text
