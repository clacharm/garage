from fastapi.testclient import TestClient

from garage import config


def test_without_data_the_first_page_is_the_settings(monkeypatch, tmp_path):
    monkeypatch.delenv("GARAGE_DATA", raising=False)
    monkeypatch.setenv("GARAGE_SETTINGS", str(tmp_path / "settings.toml"))
    monkeypatch.setattr(config, "dropbox_candidates", lambda: [])
    from garage.web.app import app

    client = TestClient(app, follow_redirects=False)
    r = client.get("/")
    assert r.status_code == 307 and r.headers["location"] == "/reglages"
    assert "Dossier des données" in client.get("/reglages").text


def test_saving_the_folder_remembers_it(garage, monkeypatch, tmp_path):
    monkeypatch.delenv("GARAGE_DATA", raising=False)
    monkeypatch.setattr(config, "dropbox_candidates", lambda: [])
    from garage.web.app import app

    client = TestClient(app, follow_redirects=False)
    r = client.post("/reglages", data={"folder": str(garage)})
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert config.data_dir() == garage
    assert "HDJ100" in client.get("/").text


def test_a_folder_without_vehicle_is_refused(garage, monkeypatch, tmp_path):
    monkeypatch.delenv("GARAGE_DATA", raising=False)
    monkeypatch.setattr(config, "dropbox_candidates", lambda: [])
    from garage.web.app import app

    client = TestClient(app, follow_redirects=False)
    empty = tmp_path / "vide"
    empty.mkdir()
    r = client.post("/reglages", data={"folder": str(empty)})
    assert "error=" in r.headers["location"]
    assert config.data_dir() is None


def test_dropbox_candidates_are_found(monkeypatch, tmp_path):
    monkeypatch.delenv("GARAGE_DATA", raising=False)
    monkeypatch.setenv("GARAGE_SETTINGS", str(tmp_path / "settings.toml"))
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    (tmp_path / "Dropbox" / "Garage_Cedric").mkdir(parents=True)
    assert config.data_dir() == tmp_path / "Dropbox" / "Garage_Cedric"
