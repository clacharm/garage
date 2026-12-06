"""The book page: the catalogue of `_livres/catalogue.toml`, each book present (Bibliothèque or Garage) or absent."""

import sqlite3
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from garage import books

OUTILS = Path(__file__).resolve().parents[1] / "outils"

CATALOGUE = """
[[livre]]
id = "AUTO-001"
rubrique = "Mécanique automobile générale"
titre = "Technologie fonctionnelle de l'automobile – Tome 1 : Le moteur et ses auxiliaires"
auteurs = ["Hubert Mèmeteau", "Bruno Collomb"]
priorite = "P1"
niveau = "N2-N3"

[[livre]]
id = "AUTO-002"
rubrique = "Mécanique automobile générale"
titre = "Technologie fonctionnelle de l'automobile – Tome 2 : Transmission, freinage, tenue de route"
priorite = "P1"

[[livre]]
id = "AUTO-008"
rubrique = "Mécanique automobile générale"
titre = "Bosch Automotive Handbook"
isbn = ["9781119911913"]
priorite = "P1"

[[livre]]
id = "AUTO-014"
rubrique = "Injection et motorisation diesel"
titre = "Diesel Engine Management: Systems and Components"
priorite = "P1"
liens = [{ label = "PDF éditeur (Lyon 1)", url = "https://link.springer.com/content/pdf/10.1007/978-3-658-03981-3.pdf" }]

[[livre]]
id = "AUTO-031"
rubrique = "Réseaux embarqués et diagnostic numérique"
titre = "The Car Hacker's Handbook"
priorite = "P1"
trouve = ["Clé USB, dossier Sécurité"]

[[livre]]
id = "TOY-006"
rubrique = "Documentation constructeur Toyota HDJ100"
titre = "Automatic Transmission Repair Manual (A442F)"

[[livre]]
id = "AUTO-034"
rubrique = "Calibration et reprogrammation moteur"
titre = "Engine Management: Advanced Tuning"
priorite = "P1"
absent = true
acces = "libre"
"""


def library_db(path: Path) -> Path:
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE works (id INTEGER PRIMARY KEY, key TEXT, title TEXT, author TEXT, category TEXT, isbn TEXT);
        INSERT INTO works (key, title, author, category, isbn) VALUES
          ('bosch|handbook', 'Automotive Handbook (10th edition)', 'Bosch', 'Auto', '978-1-119-91191-3'),
          ('reif|diesel', 'Diesel Engine Management - Systems and Components', 'Konrad Reif', 'Auto', NULL),
          ('banish|tuning', 'Engine Management Advanced Tuning', 'Greg Banish', 'Auto', NULL),
          ('x|roman', 'Le moteur de la nuit', 'X', 'Romans', NULL);
        """
    )
    con.commit()
    con.close()
    return path


@pytest.fixture
def shelf(garage, tmp_path, monkeypatch) -> Path:
    (garage / "_livres").mkdir()
    (garage / "_livres" / "catalogue.toml").write_text(CATALOGUE, encoding="utf-8")
    con = sqlite3.connect(garage / "HDJ100" / "_index" / "bibliotheque.db")
    con.executemany(
        "INSERT INTO document (family, relpath, filename, title, lang) VALUES (?, ?, ?, ?, 'FR')",
        [
            (
                "Mecanique_generale",
                "Mecanique_generale/1-Technologie Fonctionnelle de l'Automobile-le Moteur et ses Auxiliaires.pdf",
                "1-Technologie Fonctionnelle de l'Automobile-le Moteur et ses Auxiliaires.pdf",
                "1-Technologie Fonctionnelle de l'Automobile-le Moteur et ses Auxiliaires",
            ),
            (
                "Mecanique_generale",
                "Mecanique_generale/2-Technologie Fonctionnelle de l'Automobile-Transmission,Train roulant.pdf",
                "2-Technologie Fonctionnelle de l'Automobile-Transmission,Train roulant.pdf",
                "2-Technologie Fonctionnelle de l'Automobile-Transmission,Train roulant",
            ),
            (
                "01_Repair_Manual",
                "01_Repair_Manual/A442F/Boite auto A442F (extrait FSM RM616E).pdf",
                "x.pdf",
                "Boite auto A442F",
            ),
        ],
    )
    con.commit()
    con.close()
    monkeypatch.setenv("GARAGE_BIBLIOTHEQUE_DB", str(library_db(tmp_path / "library.db")))
    return garage


def by_id(root: Path) -> dict[str, books.Book]:
    return {b.id: b for b in books.with_status(root)}


def test_books_are_found_by_isbn_title_or_by_hand(shelf):
    found = by_id(shelf)
    assert found["AUTO-008"].present and found["AUTO-008"].where[0].place == "Bibliothèque › Auto"
    assert found["AUTO-014"].present and "Diesel Engine Management" in found["AUTO-014"].where[0].title
    assert found["AUTO-031"].present and found["AUTO-031"].where[0].place == "Clé USB, dossier Sécurité"
    assert not found["AUTO-034"].present  # forced absent: the match was a false friend
    assert found["TOY-006"].present and found["TOY-006"].where[0].title == "Boite auto A442F"  # by its code


def test_each_volume_goes_to_its_own_file(shelf):
    found = by_id(shelf)
    tome1, tome2 = found["AUTO-001"].where, found["AUTO-002"].where
    assert tome1[0].title.startswith("1-Technologie") and tome1[0].place == "Garage › HDJ100"
    assert tome1[0].link == (
        "/v/HDJ100/pdf?path=Mecanique_generale/1-Technologie%20Fonctionnelle%20de%20l%27Automobile-le%20Moteur"
        "%20et%20ses%20Auxiliaires.pdf"
    )
    assert tome2[0].title.startswith("2-Technologie")


def test_a_missing_library_only_leaves_the_garage(shelf, monkeypatch, tmp_path):
    monkeypatch.setenv("GARAGE_BIBLIOTHEQUE_DB", str(tmp_path / "nowhere.db"))
    found = by_id(shelf)
    assert found["AUTO-001"].present
    assert not found["AUTO-008"].present


def test_no_catalogue_is_an_empty_list(garage):
    assert books.with_status(garage) == []


def test_books_page_opens_on_category_cards(client, shelf):
    html = client.get("/livres").text
    assert "6 présents sur 7" in html
    assert 'href="/livres?rubrique=M%C3%A9canique%20automobile%20g%C3%A9n%C3%A9rale"' in html
    assert "3 livres · 3 présents" in html  # Mécanique automobile générale
    assert "Bosch Automotive Handbook" not in html  # the books are inside the cards
    inside = client.get("/livres", params={"rubrique": "Mécanique automobile générale"}).text
    assert "Bosch Automotive Handbook" in inside and "Diesel Engine Management" not in inside


def test_books_page_groups_and_filters(client, shelf):
    html = client.get("/livres", params={"statut": "tous"}).text
    assert "Mécanique automobile générale" in html and "Calibration et reprogrammation moteur" in html
    assert "link.springer.com/content/pdf/10.1007/978-3-658-03981-3.pdf" in html
    absent = client.get("/livres", params={"statut": "absent"}).text
    assert "Engine Management: Advanced Tuning" in absent and "Bosch Automotive Handbook" not in absent
    assert "🆓 libre et gratuit" in absent
    free = client.get("/livres", params={"statut": "libre"}).text
    assert "Engine Management: Advanced Tuning" in free and "Diesel Engine Management" not in free
    query = client.get("/livres", params={"q": "diesel"}).text
    assert "Diesel Engine Management" in query and "Bosch Automotive Handbook" not in query


def test_books_page_escapes_the_catalogue(client, shelf):
    path = shelf / "_livres" / "catalogue.toml"
    path.write_text(
        path.read_text(encoding="utf-8")
        + '\n[[livre]]\nid = "X"\nrubrique = "R"\ntitre = "<script>alert(1)</script>"\n'
        + 'liens = [{ label = "piège", url = "javascript:alert(1)" }]\n',
        encoding="utf-8",
    )
    html = client.get("/livres", params={"statut": "tous"}).text
    assert "<script>alert(1)</script>" not in html
    assert "javascript:alert" not in html


def test_a_broken_catalogue_is_reported(client, shelf):
    (shelf / "_livres" / "catalogue.toml").write_text("[[livre]\n", encoding="utf-8")
    html = client.get("/livres").text
    assert "catalogue.toml illisible" in html


CODEX = """# Bibliothèque technique automobile

## 2. Conventions du catalogue

| Code | Niveau |
| ---- | ------ |
| N1   | Initiation |

## 3. Mécanique automobile générale

### 3.1. Collection Dunod

| ID       | Titre                          | Auteurs                        | Édition | Langue | Niveau | Priorité | Statut |
| -------- | ------------------------------ | ------------------------------ | ------- | ------ | ------ | -------- | ------ |
| AUTO-001 | Technologie fonctionnelle – Tome 1 | Hubert Mèmeteau, Bruno Collomb | 9e      | FR     | N2-N3  | P1       | ACQUIS |

Éditeur : Dunod.

Site : https://www.dunod.com/

- AUTO-001 : 9782100861217

### 3.3. Encyclopédies techniques Bosch

| ID       | Titre                     | Auteur ou organisme | Éditeur | Édition   | Niveau | Priorité | Statut    |
| -------- | ------------------------- | ------------------- | ------- | --------- | ------ | -------- | --------- |
| AUTO-010 | Fundamentals of Automotive and Engine Technology | Konrad Reif | Springer | 2014 | N3-N4 | P2 | RECHERCHE |

#### AUTO-010 — Fundamentals

Langue : anglais.

ISBN numérique : 9783658039721.

Format : PDF-I.

PDF éditeur :
https://link.springer.com/content/pdf/10.1007/978-3-658-03972-1.pdf

## 17. Documentation constructeur Toyota HDJ100

| ID      | Référence | Désignation                | Priorité | Statut    |
| ------- | --------- | -------------------------- | -------- | --------- |
| TOY-001 | RM616E    | Land Cruiser Repair Manual | P1       | RECHERCHE |

## 18. Collection Pearson – Index ASE

| Certification | Domaine | Référence catalogue |
| ------------- | ------- | ------------------- |
| A1            | Engines | AUTO-012            |
"""


def test_import_turns_the_codex_list_into_a_catalogue(tmp_path):
    md = tmp_path / "codex.md"
    md.write_text(CODEX, encoding="utf-8")
    out = tmp_path / "_livres" / "catalogue.toml"
    result = subprocess.run(
        [sys.executable, str(OUTILS / "livres.py"), str(md), str(out)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    data = tomllib.loads(out.read_text(encoding="utf-8"))
    entries = {b["id"]: b for b in data["livre"]}
    assert list(entries) == ["AUTO-001", "AUTO-010", "TOY-001"]
    dunod = entries["AUTO-001"]
    assert dunod["rubrique"] == "Mécanique automobile générale"
    assert dunod["auteurs"] == ["Hubert Mèmeteau", "Bruno Collomb"]
    assert dunod["editeur"] == "Dunod" and dunod["isbn"] == ["9782100861217"]
    assert dunod["statut_codex"] == "ACQUIS" and dunod["langue"] == "FR"
    assert {"label": "Site", "url": "https://www.dunod.com/"} in dunod["liens"]
    bosch = entries["AUTO-010"]
    assert bosch["auteurs"] == ["Konrad Reif"] and bosch["editeur"] == "Springer" and bosch["edition"] == "2014"
    assert bosch["langue"] == "EN" and bosch["format"] == "PDF-I" and bosch["isbn"] == ["9783658039721"]
    assert bosch["liens"] == [
        {"label": "PDF éditeur", "url": "https://link.springer.com/content/pdf/10.1007/978-3-658-03972-1.pdf"}
    ]
    toyota = entries["TOY-001"]
    assert toyota["titre"] == "Land Cruiser Repair Manual (RM616E)" and toyota["vehicules"] == ["HDJ100"]
    again = subprocess.run(
        [sys.executable, str(OUTILS / "livres.py"), str(md), str(out)], capture_output=True, text=True, check=False
    )
    assert again.returncode != 0 and "existe déjà" in again.stderr  # never overwrites the hand-edited catalogue
