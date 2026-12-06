import subprocess
import sys
from pathlib import Path

import pytest

from garage import carnet, creation, indexing, vehicles

REPO = Path(__file__).resolve().parents[1]


def test_build_makes_a_listed_vehicle(tmp_path):
    (tmp_path / "HDJ100" / "_index").mkdir(parents=True)
    identity = {"vin": "SALLDHMF7AA123456", "marque": "Land Rover", "annee": "2010", "moteur": "Td5"}
    target = creation.build(tmp_path, "Defender", "Land Rover Defender 110", identity)
    assert vehicles.vehicles(tmp_path) == ["Defender", "HDJ100"]
    assert vehicles.label(tmp_path, "Defender") == "Land Rover Defender 110"
    assert vehicles.counts(target) == {"built": True, "documents": 0, "pages": 0, "epc": 0}
    assert indexing.families(target) == list(creation.FAMILIES)
    assert (target / "_index" / "schema.sql").read_text() == creation.SCHEMA.read_text()  # shipped with the app
    assert vehicles.info(target) == {
        "nom": "Land Rover Defender 110",
        "possede": True,
        "marque": "Land Rover",
        "annee": 2010,
        "motorisation": "Td5",
        "vin": "SALLDHMF7AA123456",
    }
    assert [v["marque"] for v in vehicles.owned(tmp_path)] == ["Land Rover"]
    sheet = (target / "_vehicule" / "01_Identite_vehicule.md").read_text()
    assert "| VIN | SALLDHMF7AA123456 |" in sheet and "| Immatriculation | … |" in sheet
    assert not (target / "_vehicule" / "02_Historique_entretien.csv").exists()  # the carnet holds the history
    assert (target / "_vehicule" / "Factures").is_dir() and (target / "_vehicule" / "Devis_Factures").is_dir()


@pytest.mark.parametrize("folder", ["", "_Commun", "Mon Defender", "Défender", "../x", "a" * 41])
def test_bad_folder_names_are_refused(tmp_path, folder):
    with pytest.raises(creation.Refused):
        creation.build(tmp_path, folder, "x")


def test_existing_folder_is_refused_whatever_the_case(tmp_path):
    (tmp_path / "Defender").mkdir()
    with pytest.raises(creation.Refused, match="existe déjà"):
        creation.build(tmp_path, "defender", "x")


def test_new_vehicle_from_the_app(garage, client):
    assert "/vehicules/nouveau" in client.get("/").text
    r = client.post(
        "/vehicules/nouveau",
        data={
            "dossier": "Defender",
            "nom": "Land Rover Defender 110",
            "immatriculation": "AB-123-CD",
            "vin": "sallDHMF7aa123456",
            "achat_date": "2026-10-01",
            "achat_km": "182 000",
        },
    )
    assert r.status_code == 303 and r.headers["location"].startswith("/v/Defender/?info=")
    assert "Land Rover Defender 110 est créé" in client.get(r.headers["location"]).text
    home = client.get("/").text
    assert "🚗 Land Rover Defender 110" in home and "aucun document" in home
    with carnet.connect(garage) as con:
        sheet = carnet.sheet(con, "Defender")
    assert sheet["vin"] == "SALLDHMF7AA123456" and sheet["achat_km"] == 182000
    identity = (garage / "Defender" / "_vehicule" / "01_Identite_vehicule.md").read_text()
    assert "| Date d'achat / km | 2026-10-01 / 182 000 km |" in identity
    assert client.get("/v/Defender/carnet").status_code == 200
    assert client.get("/v/Defender/search", params={"q": "moteur"}).status_code == 200


def test_new_vehicle_errors_keep_the_form(garage, client):
    r = client.post("/vehicules/nouveau", data={"dossier": "HDJ100", "nom": "Encore"})
    assert r.status_code == 400 and "existe déjà" in r.text and 'value="Encore"' in r.text
    r = client.post("/vehicules/nouveau", data={"dossier": "Defender", "achat_km": "beaucoup"})
    assert "valeur incorrecte" in r.text and not (garage / "Defender").exists()


def test_the_script_uses_the_same_code(tmp_path):
    done = subprocess.run(
        [sys.executable, str(REPO / "outils" / "new_vehicle.py"), str(tmp_path / "Spring"), "Dacia Spring"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0 and vehicles.label(tmp_path, "Spring") == "Dacia Spring"
    again = subprocess.run(
        [sys.executable, str(REPO / "outils" / "new_vehicle.py"), str(tmp_path / "spring")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert again.returncode == 1 and "existe déjà" in again.stderr
