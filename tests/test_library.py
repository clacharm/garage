"""Pages that read the Bibliothèque app (its library.db, read only): other vehicles by make, files opened directly."""

import sqlite3
from pathlib import Path

import pytest


@pytest.fixture
def library(garage, tmp_path, monkeypatch) -> Path:
    shelf = tmp_path / "Bibliotheque_Cedric" / "Auto" / "Manuels-constructeurs" / "Q-S" / "Renault"
    shelf.mkdir(parents=True)
    (shelf / "Clio_2.pdf").write_bytes(b"%PDF-1.4 clio")
    (shelf / "Master_II.pdf").write_bytes(b"%PDF-1.4 master")
    secret = tmp_path / "secret.txt"
    secret.write_text("no")
    db = tmp_path / "library.db"
    con = sqlite3.connect(db)
    con.executescript(
        """
        CREATE TABLE works (id INTEGER PRIMARY KEY, key TEXT, title TEXT, author TEXT, category TEXT, isbn TEXT,
          year INTEGER);
        CREATE TABLE files (id INTEGER PRIMARY KEY, work_id INTEGER, sha1 TEXT, ext TEXT, size INTEGER, path TEXT,
          part TEXT, part_order INTEGER DEFAULT 0);
        """
    )
    con.executemany(
        "INSERT INTO works (id, title, author, category) VALUES (?, ?, ?, ?)",
        [
            (1, "Clio 2 Ph 2 1.5 dCi", None, "Auto/Manuels-constructeurs/Q-S/Renault"),
            (2, "Master II", None, "Auto/Manuels-constructeurs/Q-S/Renault"),
            (3, "Patrol GR", None, "Auto/Manuels-constructeurs/M-N/Nissan"),
            (4, "Un roman", "X", "Romans"),
        ],
    )
    con.executemany(
        "INSERT INTO files (id, work_id, sha1, ext, size, path) VALUES (?, ?, 'x', ?, 1, ?)",
        [
            (10, 1, ".pdf", str(shelf / "Clio_2.pdf")),
            (11, 2, ".pdf", str(shelf / "Master_II.pdf")),
            (12, 4, ".txt", str(secret)),
            (13, 3, ".pdf", str(shelf / "missing.pdf")),
        ],
    )
    con.commit()
    con.close()
    monkeypatch.setenv("GARAGE_BIBLIOTHEQUE_DB", str(db))
    return db


def test_makes_are_cards(client, library):
    html = client.get("/modeles").text
    assert "Renault" in html and "2 manuels" in html
    assert "Nissan" in html and "1 manuel" in html
    assert "Romans" not in html


def test_a_make_lists_its_manuals_with_a_link_to_open_them(client, library):
    html = client.get("/modeles/Renault").text
    assert "Clio 2 Ph 2 1.5 dCi" in html and "Master II" in html
    assert "/lecteur?src=%2Fbibliotheque%2Ffichier%2F10" in html
    assert client.get("/modeles/Inconnue").status_code == 404


def test_library_files_are_served_when_they_are_pdfs_of_the_library(client, library):
    ok = client.get("/bibliotheque/fichier/10")
    assert ok.status_code == 200 and ok.content == b"%PDF-1.4 clio"
    assert ok.headers["content-type"] == "application/pdf"
    assert client.get("/bibliotheque/fichier/12").status_code == 404  # not a PDF
    assert client.get("/bibliotheque/fichier/13").status_code == 404  # file gone
    assert client.get("/bibliotheque/fichier/999").status_code == 404


def test_without_library_the_page_says_so(client, garage, monkeypatch, tmp_path):
    monkeypatch.setenv("GARAGE_BIBLIOTHEQUE_DB", str(tmp_path / "nowhere.db"))
    assert "Bibliothèque introuvable" in client.get("/modeles").text


def test_present_books_link_to_the_library_file(client, garage, library):
    (garage / "_livres").mkdir()
    (garage / "_livres" / "catalogue.toml").write_text(
        '[[livre]]\nid = "R-1"\nrubrique = "Renault"\ntitre = "Master II"\n', encoding="utf-8"
    )
    html = client.get("/livres", params={"rubrique": "Renault"}).text
    assert "/lecteur?src=%2Fbibliotheque%2Ffichier%2F11" in html


def test_add_a_vehicle(client, garage):
    form = client.get("/vehicules/nouveau").text
    assert "<form" in form
    res = client.post("/vehicules/nouveau", data={"dossier": "Kangoo", "nom": "Renault Kangoo II"})
    assert res.status_code == 303 and res.headers["location"].startswith("/v/Kangoo/?info=")
    veh = garage / "Kangoo"
    assert (veh / "_index" / "schema.sql").is_file() and (veh / "01_Repair_Manual" / "README.md").is_file()
    assert "possede = true" in (veh / "vehicule.toml").read_text(encoding="utf-8")
    assert "Kangoo" in client.get("/").text


@pytest.mark.parametrize("name", ["", "HDJ100", "../evil", "_Commun", ".cache", "a/b", "x" * 80])
def test_add_a_vehicle_refuses_bad_names(client, garage, name):
    res = client.post("/vehicules/nouveau", data={"dossier": name, "nom": "X"})
    assert res.status_code == 400
    assert not (garage.parent / "evil").exists()


def owned(garage, folder="HDJ100", marque="Renault", modele="Clio", codes=("Clio 2",)):
    codes_toml = ", ".join(f'"{c}"' for c in codes)
    (garage / folder / "vehicule.toml").write_text(
        f'nom = "{marque} {modele}"\npossede = true\nmarque = "{marque}"\nmodele = "{modele}"\ncodes = [{codes_toml}]\n',
        encoding="utf-8",
    )


def test_my_makes_come_first_as_favourites(client, garage, library):
    owned(garage, marque="Renault")
    (garage / "Spring" / "_index").mkdir(parents=True)
    (garage / "Spring" / "vehicule.toml").write_text(
        'possede = true\nmarque = "Dacia"\nmodele = "Spring"\n', encoding="utf-8"
    )
    html = client.get("/modeles").text
    favourites, others = html.split("Toutes les marques")
    assert "Renault" in favourites and "Dacia" in favourites  # Dacia: no manual in the library, still listed
    assert "Nissan" in others and "Nissan" not in favourites


def test_a_make_page_puts_my_vehicle_first_with_its_books_and_manuals(client, garage, library):
    owned(garage, marque="Renault", modele="Clio", codes=("Clio 2",))
    (garage / "_livres").mkdir()
    (garage / "_livres" / "catalogue.toml").write_text(
        '[[livre]]\nid = "REN-001"\nrubrique = "Documentation constructeur Renault"\ntitre = "Clio repair manual"\n'
        'vehicules = ["HDJ100"]\n',
        encoding="utf-8",
    )
    html = client.get("/modeles/Renault").text
    mine, rest = html.split("Autres manuels Renault")
    assert "🚗" in mine and "/v/HDJ100/" in mine
    assert "Clio repair manual" in mine  # catalogue book of my vehicle
    assert "Clio 2 Ph 2 1.5 dCi" in mine  # library manual matching my model
    assert "Master II" in rest and "Master II" not in mine


def test_vehicle_books_leave_the_topic_cards_for_the_makes_card(client, garage, library):
    owned(garage, marque="Renault")
    (garage / "_livres").mkdir()
    (garage / "_livres" / "catalogue.toml").write_text(
        '[[livre]]\nid = "A"\nrubrique = "Mécanique générale"\ntitre = "Un livre"\n\n'
        '[[livre]]\nid = "REN-001"\nrubrique = "Documentation constructeur Renault"\ntitre = "Clio repair manual"\n'
        'vehicules = ["HDJ100"]\n',
        encoding="utf-8",
    )
    html = client.get("/livres").text
    assert "Mécanique générale" in html
    assert "Documentation constructeur Renault" not in html
    assert 'href="/modeles"' in html and "Constructeurs" in html


def test_make_pages_have_a_filter_field(client, garage, library):
    assert 'class="filter"' in client.get("/modeles").text
    assert 'class="filter"' in client.get("/modeles/Renault").text


def add_bundle(library_db, tmp_path):
    from pdfbundle import pack

    src = tmp_path / "sections"
    src.mkdir()
    (src / "GI.pdf").write_bytes(b"%PDF-1.4 gi")
    (src / "EM.pdf").write_bytes(b"%PDF-1.4 em")
    archive = (
        tmp_path / "Bibliotheque_Cedric" / "Auto" / "Manuels-constructeurs" / "M-N" / "Nissan" / "Nissan-E11.manuel.zip"
    )
    archive.parent.mkdir(parents=True)
    pack([(src / "GI.pdf", "GI"), (src / "EM.pdf", "EM")], archive, title="Nissan Note E11")
    con = sqlite3.connect(library_db)
    con.execute("CREATE TABLE sections (file_id INTEGER, pos INTEGER, file TEXT, label TEXT, size INTEGER)")
    con.execute(
        "INSERT INTO works (id, title, category) VALUES (5, 'Nissan-E11', 'Auto/Manuels-constructeurs/M-N/Nissan')"
    )
    con.execute(
        "INSERT INTO files (id, work_id, sha1, ext, size, path) VALUES (20, 5, 'z', '.manuel.zip', 1, ?)",
        [str(archive)],
    )
    con.executemany("INSERT INTO sections VALUES (20, ?, ?, ?, 1)", [(0, "GI.pdf", "GI"), (1, "EM.pdf", "EM")])
    con.commit()
    con.close()


def test_a_bundled_manual_lists_its_sections_and_opens_them(client, garage, library, tmp_path):
    add_bundle(library, tmp_path)
    html = client.get("/modeles/Nissan").text
    assert "Nissan-E11" in html and "pas de PDF" not in html.split("Nissan-E11")[1].split("</tr>")[0]
    assert "%2Fbibliotheque%2Ffichier%2F20%2Fsection%2F1" in html and ">📖 EM<" in html
    section = client.get("/bibliotheque/fichier/20/section/1")
    assert section.status_code == 200 and section.content == b"%PDF-1.4 em"
    assert client.get("/bibliotheque/fichier/20/section/9").status_code == 404
    assert client.get("/bibliotheque/fichier/10/section/0").status_code == 404  # a plain PDF has no sections
    assert client.get("/lecteur", params={"src": "/bibliotheque/fichier/20/section/0"}).status_code == 200
