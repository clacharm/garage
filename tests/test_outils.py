"""The maintenance scripts of `outils/`: each one takes the folder of a vehicle and works on it."""

import csv
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

pymupdf = pytest.importorskip("pymupdf")

OUTILS = Path(__file__).resolve().parents[1] / "outils"


def run(script: str, *args: str | Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(OUTILS / script), *map(str, args)], capture_output=True, text=True, check=False
    )


def make_pdf(path: Path, pages: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800), text)
    doc.save(path)
    doc.close()


ENGLISH = (
    "The turbocharger is checked and the boost pressure is measured. Remove the turbo and the intake pipe, "
    "then inspect the impeller of the turbocharger for damage and the shaft for play. " * 3
)
FRENCH = (
    "Le turbocompresseur est contrôlé et la pression de suralimentation est mesurée. Déposer le turbo et "
    "la durite, puis vérifier la roue du turbo et le jeu de l'arbre dans le carter. " * 3
)


@pytest.fixture
def vehicle(tmp_path) -> Path:
    veh = tmp_path / "Garage_Cedric" / "Toyota"
    result = run("new_vehicle.py", veh, "Toyota Land Cruiser")
    assert result.returncode == 0, result.stderr
    make_pdf(veh / "02_Engine" / "Turbo (RM616E).pdf", [ENGLISH, "Turbocharger RM616E torque 25 N.m. " * 10])
    make_pdf(veh / "_traductions_FR" / "02_Engine" / "Turbo (FR).pdf", [FRENCH])
    make_pdf(veh / "01_Repair_Manual" / "MANUEL ATELIER tout-en-un.pdf", [ENGLISH])  # old assembly: skipped
    (veh / "05_EPC" / "epc_megazip.csv").write_text(
        "groupe,ref,libelle\nEngine,17201-17040,Turbocharger assembly\nEngine,27060-17010\n", encoding="utf-8"
    )
    return veh


def test_new_vehicle_builds_the_standard_tree(tmp_path):
    veh = tmp_path / "Dacia"
    result = run("new_vehicle.py", veh, "Dacia Spring")
    assert result.returncode == 0, result.stderr
    for fam in ("01_Repair_Manual", "05_EPC", "12_Community"):
        assert (veh / fam / "README.md").is_file()
    assert (veh / "_index" / "schema.sql").read_text(encoding="utf-8").count("CREATE TABLE") > 10
    assert not (veh / "_vehicule" / "02_Historique_entretien.csv").exists()  # the carnet holds the history
    assert 'nom = "Dacia Spring"\npossede = true' in (veh / "vehicule.toml").read_text(encoding="utf-8")
    assert not (veh / "_outils").exists()  # the scripts live in the garage repository now
    readme = (veh / "README.md").read_text(encoding="utf-8")
    assert "# Dacia Spring" in readme
    assert "outils/build_index.py" in readme
    assert "_outils/" not in readme


def test_new_vehicle_never_overwrites_an_existing_vehicle(tmp_path):
    veh = tmp_path / "Dacia"
    assert run("new_vehicle.py", veh, "Dacia Spring").returncode == 0
    (veh / "README.md").write_text("mes notes", encoding="utf-8")
    result = run("new_vehicle.py", veh, "Dacia Spring")
    assert result.returncode != 0
    assert (veh / "README.md").read_text(encoding="utf-8") == "mes notes"


def test_build_index_fills_documents_pages_and_parts(vehicle):
    result = run("build_index.py", vehicle)
    assert result.returncode == 0, result.stderr
    con = sqlite3.connect(vehicle / "_index" / "bibliotheque.db")
    docs = {row[0]: row[1:] for row in con.execute("SELECT relpath, family, lang, pages, has_text, ref FROM document")}
    assert docs == {
        "02_Engine/Turbo (RM616E).pdf": ("02_Engine", "EN", 2, 1, "RM616E"),
        "_traductions_FR/02_Engine/Turbo (FR).pdf": ("_traductions_FR", "FR", 1, 1, None),
    }
    hits = con.execute("SELECT page FROM page_fts WHERE page_fts MATCH 'impeller'").fetchall()
    assert hits == [(1,)]
    assert con.execute("SELECT groupe, ref, libelle FROM epc ORDER BY ref").fetchall() == [
        ("Engine", "17201-17040", "Turbocharger assembly"),
        ("Engine", "27060-17010", ""),
    ]
    assert con.execute("SELECT COUNT(*) FROM part_ref").fetchone() == (0,)  # parts schema created too
    con.close()


def test_build_index_replaces_the_previous_index(vehicle):
    assert run("build_index.py", vehicle).returncode == 0
    (vehicle / "02_Engine" / "Turbo (RM616E).pdf").unlink()
    assert run("build_index.py", vehicle).returncode == 0
    con = sqlite3.connect(vehicle / "_index" / "bibliotheque.db")
    assert con.execute("SELECT COUNT(*) FROM document").fetchone() == (1,)
    con.close()


def test_built_index_is_read_by_the_application(vehicle):
    from garage.vehicles import counts, vehicles

    assert run("build_index.py", vehicle).returncode == 0
    assert vehicles(vehicle.parent) == ["Toyota"]
    assert counts(vehicle) == {"built": True, "documents": 2, "pages": 3, "epc": 2}


def test_recherche_finds_pages_with_filters(vehicle):
    assert run("build_index.py", vehicle).returncode == 0
    result = run("recherche.py", vehicle, "turbo*")
    assert result.returncode == 0, result.stderr
    assert "Turbo (RM616E).pdf — p.1 (EN)" in result.stdout
    assert "Turbo (FR).pdf — p.1 (FR)" in result.stdout
    french = run("recherche.py", vehicle, "turbo*", "--langue", "fr")
    assert "(FR)" in french.stdout
    assert "(EN)" not in french.stdout
    family = run("recherche.py", vehicle, "turbo*", "--famille", "02_Engine", "--max", "1")
    assert family.stdout.count("→ 02_Engine/") == 1


def test_recherche_reports_a_bad_query_or_a_missing_index(vehicle):
    assert "Aucun résultat" in run("recherche.py", vehicle, "turbo").stdout  # a new vehicle has an empty index
    (vehicle / "_index" / "bibliotheque.db").unlink()
    assert run("recherche.py", vehicle, "turbo").returncode == 1  # no index at all
    assert run("build_index.py", vehicle).returncode == 0
    assert "Aucun résultat" in run("recherche.py", vehicle, "carburateur").stdout
    bad = run("recherche.py", vehicle, '"turbo')
    assert bad.returncode == 1
    assert "Requête invalide" in bad.stderr


def test_inventory_lists_every_pdf(vehicle):
    result = run("inventory.py", vehicle)
    assert result.returncode == 0, result.stderr
    with open(vehicle / "_index" / "inventaire.csv", encoding="utf-8") as fh:
        rows = {r["rel"]: r for r in csv.DictReader(fh)}
    assert len(rows) == 3  # the inventory keeps the skipped assemblies
    assert rows["02_Engine/Turbo (RM616E).pdf"]["pages"] == "2"
    assert rows["_traductions_FR/02_Engine/Turbo (FR).pdf"]["lang"] == "FR"
    markdown = (vehicle / "_index" / "INVENTAIRE.md").read_text(encoding="utf-8")
    assert markdown.startswith("# Inventaire de la bibliothèque Toyota")
    assert "3 PDF" in markdown


def test_liaisons_points_to_real_pages(vehicle):
    (vehicle / "_fiches" / "Turbo.md").write_text("# Turbo\n", encoding="utf-8")
    assert run("build_index.py", vehicle).returncode == 0
    result = run("liaisons.py", vehicle)
    assert result.returncode == 0, result.stderr
    text = (vehicle / "_index" / "LIAISONS.md").read_text(encoding="utf-8")
    turbo = text.split("## Turbocompresseur")[1].split("## ")[0]
    assert "[`_fiches/Turbo.md`](../_fiches/Turbo.md)" in turbo
    assert "**02_Engine** — Turbo (RM616E).pdf p." in turbo
    assert "**_traductions_FR** — Turbo (FR).pdf p.1" in turbo
    assert "_outils/" not in text


def test_build_index_and_inventory_read_the_sections_of_a_manuel_zip(vehicle, tmp_path):
    from pdfbundle import pack

    src = tmp_path / "sections"
    make_pdf(src / "EC.pdf", [ENGLISH])
    make_pdf(src / "GI.pdf", ["General information about the vehicle and the safety rules of the workshop. " * 4])
    pack([src / "GI.pdf", src / "EC.pdf"], vehicle / "02_Engine" / "Note E11.manuel.zip", title="Note E11")
    assert run("build_index.py", vehicle).returncode == 0
    con = sqlite3.connect(vehicle / "_index" / "bibliotheque.db")
    rows = con.execute(
        "SELECT relpath, family, filename, title, pages FROM document WHERE relpath LIKE '%manuel.zip%' ORDER BY 1"
    ).fetchall()
    assert rows == [
        ("02_Engine/Note E11.manuel.zip/EC.pdf", "02_Engine", "EC.pdf", "Note E11 — EC", 1),
        ("02_Engine/Note E11.manuel.zip/GI.pdf", "02_Engine", "GI.pdf", "Note E11 — GI", 1),
    ]
    hit = con.execute(
        "SELECT d.relpath, f.page FROM page_fts f JOIN document d ON d.id = f.doc_id WHERE page_fts MATCH 'workshop'"
    ).fetchall()
    assert hit == [("02_Engine/Note E11.manuel.zip/GI.pdf", 1)]
    con.close()
    assert run("inventory.py", vehicle).returncode == 0
    with open(vehicle / "_index" / "inventaire.csv", encoding="utf-8") as fh:
        rels = {r["rel"] for r in csv.DictReader(fh)}
    assert "02_Engine/Note E11.manuel.zip/EC.pdf" in rels
    assert "02_Engine/Note E11.manuel.zip" not in rels


def test_build_index_reports_a_damaged_archive_and_goes_on(vehicle):
    (vehicle / "02_Engine" / "Broken.manuel.zip").write_bytes(b"not a zip")
    result = run("build_index.py", vehicle)
    assert result.returncode == 0
    assert "Broken.manuel.zip" in result.stderr
    assert "Documents indexés : 2" in result.stdout


@pytest.mark.parametrize("script", ["build_index.py", "inventory.py", "liaisons.py"])
def test_scripts_refuse_a_folder_that_is_not_a_vehicle(tmp_path, script):
    result = run(script, tmp_path / "nowhere")
    assert result.returncode != 0
    assert "n'est pas un dossier de véhicule" in result.stderr
