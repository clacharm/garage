import pytest
from test_factures import tiny_pdf

from garage import carnet, factures, indexing, ocr, recherche
from garage.web.app import mark_words


def test_words_ignore_accents_and_capitals():
    assert recherche.words('  Échappement "FAP" ') == ["echappement", "fap"]
    assert recherche.matches(["echappement", "fap"], "Silencieux d'ÉCHAPPEMENT", None, "version FAP")
    assert not recherche.matches(["echappement", "turbo"], "échappement")
    assert not recherche.matches([], "tout")
    assert recherche.snippet("a " * 200 + "Filtre à HUILE ici", ["huile"]).startswith("…")


def test_manual_query_quotes_every_word():
    assert recherche.manual_query("1HD-FTE O'ring") == '"1HD-FTE" "O\'ring"*'
    assert recherche.manual_query(' " ') == ""


def test_mark_words_escapes_and_marks():
    assert str(mark_words("Vidange <b>moteur</b> ÉTÉ", "vidange ete")) == (
        "<mark>Vidange</mark> &lt;b&gt;moteur&lt;/b&gt; <mark>ÉTÉ</mark>"
    )


@pytest.fixture
def book(garage):
    with carnet.connect(garage) as con:
        work = carnet.save(
            con,
            carnet.KINDS["entretien"],
            {"date": "2026-09-14", "km": 123456, "par": "moi", "operations": "Vidange moteur"},
            vehicule="HDJ100",
        )
        carnet.save_lines(con, work, [{"ref": "90915-YZZJ1", "libelle": "Filtre à huile", "quantite": 1, "prix": 18}])
        carnet.save(
            con, carnet.KINDS["contact"], {"categorie": "casse", "nom": "Casse du Sud", "activite": "Pièces 4x4"}
        )
        carnet.save(con, carnet.KINDS["note"], {"texte": "Racheter de l'huile", "priorite": "normale", "fait": 0})
        factures.save_text(
            con, "HDJ100", "_vehicule/Factures/f.pdf", "GARAGE X\nREMPLACEMENT ÉCHAPPEMENT 120,00", "OCR"
        )
    return garage


def test_carnet_search_by_part_reference_and_invoice_text(book):
    with carnet.connect(book) as con:
        assert [r["operations"] for r in recherche.search(con, "yzzj1")["entretien"]] == ["Vidange moteur"]
        found = recherche.search(con, "huile")
        assert set(found) == {"entretien", "note"}  # the part line, the general reminder
        invoices = recherche.search(con, "echappement")["facture"]
        assert invoices[0]["nom"] == "f.pdf" and "ÉCHAPPEMENT" in invoices[0]["extrait"]
        assert recherche.search(con, "echappement", vehicule="Scudo") == {}
        assert recherche.search(con, "  ") == {}


def test_search_page_everywhere(book, client):
    html = client.get("/recherche", params={"q": "huile"}).text
    assert "🔧 Entretiens" in html and "📝 Pense-bête" in html and "<mark>huile</mark>" in html
    assert "/carnet/entretien/1" in html
    manuals = client.get("/recherche", params={"q": "cylinder"}).text
    assert "📚 Dans les manuels" in manuals and "Engine manual.pdf — p.12" in manuals
    assert "Rien trouvé" in client.get("/recherche", params={"q": "introuvable"}).text
    assert 'action="/recherche"' in client.get("/").text  # the search field of the header


def test_vehicle_search_shows_the_carnet_and_survives_odd_words(book, client):
    html = client.get("/v/HDJ100/search", params={"q": "vidange"}).text
    assert "📒 Dans le carnet" in html and "<mark>Vidange</mark> moteur" in html
    odd = client.get("/v/HDJ100/search", params={"q": "cylinder-head"})  # « - » is FTS syntax: retried quoted
    assert odd.status_code == 200 and "Requête invalide" not in odd.text


@pytest.mark.skipif(ocr.tool("pdftotext") is None, reason="pdftotext absent")
def test_add_a_manual_and_find_it(garage, client):
    assert indexing.families(garage / "HDJ100") == ["01_Repair_Manual"]
    pdf = tiny_pdf(*[f"Torque converter clutch inspection and the transfer case, step {n}" for n in range(5)])
    r = client.post(
        "/v/HDJ100/documents",
        data={"famille": "01_Repair_Manual"},
        files={"fichier": ("Transfer case.pdf", pdf, "application/pdf")},
    )
    assert r.status_code == 303 and "1%20page%20index" in r.headers["location"]
    assert "1 page indexée (EN)" in client.get(r.headers["location"]).text
    html = client.get("/v/HDJ100/search", params={"q": "converter"}).text
    assert "Transfer case.pdf — p.1" in html
    again = client.post(
        "/v/HDJ100/documents",
        data={"famille": "01_Repair_Manual", "francais": "1"},
        files={"fichier": ("Transfer case.pdf", pdf, "application/pdf")},
    )
    assert "_traductions_FR/01_Repair_Manual/Transfer%20case.pdf" in again.headers["location"]


def test_add_document_refuses_bad_input(garage, client):
    r = client.post(
        "/v/HDJ100/documents", data={"famille": "01_Repair_Manual"}, files={"fichier": ("x.pdf", b"pas un pdf")}
    )
    assert "Seuls les PDF" in client.get(r.headers["location"]).text
    r = client.post("/v/HDJ100/documents", data={"famille": "../.."}, files={"fichier": ("x.pdf", b"%PDF")})
    assert "Famille inconnue" in client.get(r.headers["location"]).text


def test_invoice_snippet_is_marked_and_gone_files_are_left_out(book, client):
    invoice = book / "HDJ100" / "_vehicule" / "Factures" / "f.pdf"
    assert "Factures et devis" not in client.get("/recherche", params={"q": "echappement"}).text  # no file
    invoice.parent.mkdir(parents=True)
    invoice.write_bytes(b"%PDF")
    html = client.get("/recherche", params={"q": "echappement"}).text
    assert "<mark>ÉCHAPPEMENT</mark>" in html
    assert recherche.plain("…É") == "…e"
