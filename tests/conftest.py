import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def build_index(vroot: Path) -> None:
    (vroot / "_index").mkdir(parents=True)
    con = sqlite3.connect(vroot / "_index" / "bibliotheque.db")
    con.executescript(
        """
        CREATE TABLE document (id INTEGER PRIMARY KEY, family TEXT, relpath TEXT UNIQUE, filename TEXT,
          title TEXT, ref TEXT, lang TEXT, pages INTEGER, has_text INTEGER, size_mb REAL);
        CREATE VIRTUAL TABLE page_fts USING fts5(text, doc_id UNINDEXED, page UNINDEXED, tokenize='unicode61');
        CREATE TABLE epc (groupe TEXT, ref TEXT, libelle TEXT);
        CREATE VIRTUAL TABLE epc_fts USING fts5(groupe, ref, libelle, tokenize='unicode61');
        INSERT INTO document (id, family, relpath, filename, lang) VALUES
          (1, '01_Repair_Manual', '01_Repair_Manual/Engine manual.pdf', 'Engine manual.pdf', 'EN');
        INSERT INTO page_fts (text, doc_id, page) VALUES ('Torque the <b>cylinder head</b> bolts to 90 Nm', 1, 12);
        INSERT INTO epc VALUES ('Engine', '27060-17010', 'Alternator assembly');
        INSERT INTO epc_fts VALUES ('Engine', '27060-17010', 'Alternator assembly');
        """
    )
    con.commit()
    con.close()


@pytest.fixture
def garage(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "Garage_Cedric"
    veh = root / "HDJ100"
    build_index(veh)
    (veh / "01_Repair_Manual").mkdir()
    (veh / "01_Repair_Manual" / "Engine manual.pdf").write_bytes(b"%PDF-1.4 en")
    (veh / "_traductions_FR" / "01_Repair_Manual").mkdir(parents=True)
    (veh / "_traductions_FR" / "01_Repair_Manual" / "Engine manual (FR).pdf").write_bytes(b"%PDF-1.4 fr")
    (veh / "_vehicule").mkdir()
    (veh / "_vehicule" / "01_Identite_vehicule.md").write_text(
        "# Identité\n\n- **Modèle** : Land Cruiser\n"
        "- [piège](javascript:alert(1)) et [manuel](../01_Repair_Manual/Engine manual.pdf)\n",
        encoding="utf-8",
    )
    (veh / "_fiches").mkdir()
    (veh / "_fiches" / "Couple_de_serrage.md").write_text(
        "# Couples\n| a | b |\n|---|---|\n| 1 | 2 |\n", encoding="utf-8"
    )
    (veh / ".secret.pdf").write_bytes(b"hidden")
    (root / "Autre").mkdir()  # not a vehicle: no _index
    monkeypatch.setenv("GARAGE_DATA", str(root))
    monkeypatch.setenv("GARAGE_SETTINGS", str(tmp_path / "settings.toml"))
    monkeypatch.setenv("GARAGE_SECRETS", str(tmp_path / "secrets.toml"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return root


@pytest.fixture
def client(garage) -> TestClient:
    from garage.web.app import app

    return TestClient(app, follow_redirects=False)
