"""/api/update: look for a newer release and install it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from garage import updater
from garage.web import update_api as update_routes


@pytest.fixture
def client() -> TestClient:
    from garage.web.app import app

    return TestClient(app, follow_redirects=False)


def test_settings_page_has_the_update_section(client: TestClient) -> None:
    from garage.web.app import app

    page = TestClient(app).get("/reglages").text
    assert 'id="maj"' in page and "/static/update.js" in page


def _status(**kw: Any) -> updater.UpdateStatus:
    base: dict[str, Any] = {"current": "1.4.2", "latest": "1.5.0", "newer": True, "kind": "rpm"}
    base.update(kw)
    return updater.UpdateStatus(**base)


def test_check_returns_status(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update_routes.updater, "check", lambda config, **kw: _status(asset="a.rpm", can_install=True))
    data = client.get("/api/update/check").json()
    assert data["newer"] is True and data["latest"] == "1.5.0" and data["can_install"] is True


def test_install_refused_when_up_to_date(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update_routes.updater, "current_kind", lambda: ("rpm", 1, Path("/usr/bin/Garage")))
    monkeypatch.setattr(update_routes.updater, "check", lambda config, **kw: _status(newer=False, latest="1.4.2"))
    res = client.post("/api/update/install")
    assert res.status_code == 409


def test_install_from_sources_refused(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update_routes.updater, "current_kind", lambda: ("source", 0, None))
    monkeypatch.setattr(
        update_routes.updater, "check", lambda config, **kw: _status(kind="source", reason="lancé depuis les sources")
    )
    res = client.post("/api/update/install")
    assert res.status_code == 409
    assert "sources" in res.json()["detail"]


def test_install_runs_installer(client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    def fake_install(config: updater.UpdaterConfig, asset: updater.Asset, **kw: Any) -> updater.InstallPlan:
        seen["asset"] = asset
        seen.update(kw)
        return updater.InstallPlan(package=asset.name, restarting=True, message="redémarrage")

    monkeypatch.setattr(update_routes.updater, "current_kind", lambda: ("rpm", 4242, Path("/usr/bin/Garage")))
    monkeypatch.setattr(
        update_routes.updater,
        "check",
        lambda config, **kw: _status(asset="Garage-0.12.0-1.x86_64.rpm", asset_url="https://x/a.rpm", can_install=True),
    )
    monkeypatch.setattr(update_routes.updater, "cache_dir", lambda name: tmp_path)
    monkeypatch.setattr(update_routes.updater, "install", fake_install)
    data = client.post("/api/update/install").json()
    assert data == {
        "version": "1.5.0",
        "package": "Garage-0.12.0-1.x86_64.rpm",
        "restarting": True,
        "message": "redémarrage",
    }
    assert seen["asset"].url == "https://x/a.rpm"
    assert seen["app_pid"] == 4242 and seen["kind"] == "rpm"


def test_install_error_is_reported(client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def boom(*a: Any, **kw: Any) -> updater.InstallPlan:
        raise updater.UpdateError("installation annulée ou refusée")

    monkeypatch.setattr(update_routes.updater, "current_kind", lambda: ("rpm", 1, Path("/usr/bin/Garage")))
    monkeypatch.setattr(
        update_routes.updater, "check", lambda config, **kw: _status(asset="a.rpm", asset_url="u", can_install=True)
    )
    monkeypatch.setattr(update_routes.updater, "cache_dir", lambda name: tmp_path)
    monkeypatch.setattr(update_routes.updater, "install", boom)
    res = client.post("/api/update/install")
    assert res.status_code == 500
    assert "annulée" in res.json()["detail"]
