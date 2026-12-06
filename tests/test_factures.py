import pytest

from garage import carnet, factures, ocr

# laid out like `pdftotext -layout` of a garage invoice (made-up garage and customer)
INVOICE = """\
GARAGE DES PINS - 4X4 SERVICE
 12, RUE DES ÉRABLES

 01000 BOURG-EN-BRESSE
 Tél : 04 74 00 00 00
 Email : atelier@garagedespins.fr
 Site web : http:\\\\www.garagedespins.fr
                                                                         CLIENT EXEMPLE
           Facture                                                       1 RUE DU CLIENT
       Numéro                  Date          Code client
     FA001234           14/09/2026          411CLI001

Immatriculation : AB - 123 - CD            N° de série : JTEHC05J500012345        Km : 123 456

                     Description                                Qté      P.U. HT       Montant HT       Mnt TTC
VIDANGE MOTEUR                                                  0,00
90915-YZZJ1 FILTRE A HUILE                                      1,00        15,00            15,00         18,00
HUILE 15W40                                                     8,00         9,50            76,00         91,20
MAIN D'OEUVRE TYPE 1                                            1,50        91,00           136,50        163,80
                                                                                          Total HT          227,50
                                                                                          Total TVA          45,50
                                                                                          Total TTC         273,00
"""


def test_parse_reads_the_useful_values():
    found = factures.parse(INVOICE)
    assert found["type"] == "facture" and found["date"] == "2026-09-14" and found["total"] == 273.0
    assert found["km"] == 123456 and found["vin"] == "JTEHC05J500012345" and found["immatriculation"] == "AB-123-CD"
    assert found["garage"] == {
        "nom": "GARAGE DES PINS - 4X4 SERVICE",
        "adresse": "12, RUE DES ÉRABLES\n01000 BOURG-EN-BRESSE",
        "telephone": "04 74 00 00 00",
        "email": "atelier@garagedespins.fr",
        "web": "http://www.garagedespins.fr",
    }
    assert found["lignes"] == [
        {"ref": "90915-YZZJ1", "libelle": "FILTRE A HUILE", "quantite": 1.0, "prix": 18.0},
        {"ref": "", "libelle": "HUILE 15W40", "quantite": 8.0, "prix": 11.4},
        {"ref": "", "libelle": "MAIN D'OEUVRE TYPE 1", "quantite": 1.5, "prix": 109.2},
    ]


def test_parse_quote_and_other_dates():
    found = factures.parse("ATELIER X\nDevis n° 12 du 3 mars 2026\nKm : \nDate MEC :\n")
    assert found["type"] == "devis" and found["date"] == "2026-03-03" and found["km"] is None
    assert factures.parse("x\n31/02/2026 puis 01.04.26\n")["date"] == "2026-04-01"  # an impossible date is skipped


def test_match_contact():
    contacts = {
        1: {"nom": "Garage du Centre"},
        2: {"nom": "Garage des Pins"},
        3: {"nom": "OL", "web": "www.onlyland.fr"},
    }
    assert factures.match_contact({"nom": "GARAGE DES PINS - 4X4 SERVICE"}, contacts) == 2
    assert factures.match_contact({"nom": "Autre", "email": "contact@onlyland.fr"}, contacts) == 3
    assert factures.match_contact({"nom": "ONLY"}, contacts) is None
    assert factures.match_contact({"nom": "X"}, contacts) is None


def test_name_missed_by_the_ocr_comes_from_the_domain():
    text = INVOICE.split("\n", 1)[1]  # the first line (the name, often a logo) is lost
    found = factures.parse(text)
    assert found["garage"]["nom"] == "Garagedespins"
    assert found["garage"]["adresse"] == "12, RUE DES ÉRABLES\n01000 BOURG-EN-BRESSE"


def test_store_keeps_files_apart(tmp_path):
    first = factures.store(tmp_path, "../../Facture: 14/09.PDF", b"%PDF")
    assert first == "_vehicule/Factures/09.pdf"  # no folder escape; the last part of the name is kept
    assert factures.store(tmp_path, "09.pdf", b"%PDF") == "_vehicule/Factures/09 (2).pdf"
    with pytest.raises(ocr.Unreadable, match="HEIC"):
        factures.store(tmp_path, "photo.heic", b"x")
    assert set(factures.files(tmp_path)) == {"_vehicule/Factures/09 (2).pdf", "_vehicule/Factures/09.pdf"}


def test_missing_tesseract_is_explained(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "tool", lambda name: None)
    image = tmp_path / "f.jpg"
    image.write_bytes(b"x")
    with pytest.raises(ocr.Unreadable, match="dnf install tesseract"):
        ocr.read(image)
    with pytest.raises(ocr.Unreadable, match="Format non lu"):
        ocr.read(tmp_path / "f.heic")


@pytest.fixture
def reading(monkeypatch):
    monkeypatch.setattr(ocr, "read", lambda path: (INVOICE, "texte du PDF"))


def test_upload_read_and_create_the_maintenance(garage, client, reading):
    r = client.post("/v/HDJ100/factures", files={"fichier": ("facture pins.pdf", b"%PDF-1.4", "application/pdf")})
    assert r.status_code == 303
    detail = client.get(r.headers["location"]).text
    assert "GARAGE DES PINS" in detail and "273 €" in detail and "Créer sa fiche d" in detail
    assert (garage / "HDJ100" / "_vehicule" / "Factures" / "facture pins.pdf").read_bytes() == b"%PDF-1.4"
    facture_id = int(r.headers["location"].rsplit("/", 1)[1])

    form = client.get("/carnet/entretien/nouveau", params={"vehicule": "HDJ100", "facture": facture_id}).text
    assert 'value="2026-09-14"' in form and 'value="123456"' in form and 'value="90915-YZZJ1"' in form
    assert "facture pins.pdf" in form and f'name="facture_id" value="{facture_id}"' in form

    data = {
        "vehicule": "HDJ100",
        "retour": "/v/HDJ100/carnet",
        "date": "2026-09-14",
        "km": "123456",
        "par": "garage",
        "operations": "Vidange",
        "cout": "273",
        "facture_id": str(facture_id),
        "ligne_ref": ["90915-YZZJ1"],
        "ligne_libelle": ["FILTRE A HUILE"],
        "ligne_quantite": ["1"],
        "ligne_prix": ["18"],
    }
    assert client.post("/carnet/entretien/enregistrer", data=data).status_code == 303
    with carnet.connect(garage) as con:
        work = carnet.records(con, carnet.KINDS["entretien"], "HDJ100")[0]
        assert work["facture_id"] == facture_id and factures.get(con, facture_id)["entretien_id"] == work["id"]
    listing = client.get("/v/HDJ100/factures").text
    assert "Entretien du" in listing and "facture pins.pdf" in listing
    assert f"/v/HDJ100/factures/{facture_id}" in client.get("/v/HDJ100/carnet").text


def test_new_contact_link_prefills_the_garage(garage, client, reading):
    r = client.post("/v/HDJ100/factures", files={"fichier": ("f.pdf", b"%PDF", "application/pdf")})
    detail = client.get(r.headers["location"]).text
    link = detail.split('href="/carnet/contact/nouveau?')[1].split('"')[0].replace("&amp;", "&")
    form = client.get("/carnet/contact/nouveau?" + link).text
    assert 'value="GARAGE DES PINS - 4X4 SERVICE"' in form and "04 74 00 00 00" in form and "BOURG-EN-BRESSE" in form


def test_only_invoice_folders_can_be_read(garage, client, reading):
    assert (
        client.post("/v/HDJ100/factures/lire", data={"chemin": "01_Repair_Manual/Engine manual.pdf"}).status_code == 404
    )
    assert client.post("/v/HDJ100/factures/lire", data={"chemin": "_vehicule/Factures/../../x.pdf"}).status_code == 404
    other = garage / "HDJ100" / "_vehicule" / "Devis_Factures"
    other.mkdir(parents=True)
    (other / "devis.pdf").write_bytes(b"%PDF")
    r = client.post("/v/HDJ100/factures/lire", data={"chemin": "_vehicule/Devis_Factures/devis.pdf"})
    assert r.status_code == 303 and "/v/HDJ100/factures/" in r.headers["location"]


def test_unreadable_upload_shows_the_reason(garage, client):
    r = client.post("/v/HDJ100/factures", files={"fichier": ("photo.heic", b"x", "image/heic")})
    assert r.status_code == 303 and "HEIC" in client.get(r.headers["location"]).text


def tiny_pdf(*lines: str) -> bytes:
    """A one-page PDF with a text layer (Helvetica, one line each), written by hand."""
    shown = " 0 -16 Td ".join(f"({line}) Tj" for line in lines)
    stream = f"BT /F1 12 Tf 50 750 Td {shown} ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


@pytest.mark.skipif(ocr.tool("pdftotext") is None, reason="pdftotext absent")
def test_pdf_text_layer_is_read_without_ocr(tmp_path):
    pdf = tmp_path / "facture.pdf"
    pdf.write_bytes(tiny_pdf("GARAGE DES PINS  Facture du 14/09/2026  Total TTC 273,00 euros  merci de votre visite"))
    text, how = ocr.read(pdf)
    assert how == "texte du PDF" and "Total TTC 273,00" in text
    assert factures.parse(text)["total"] == 273.0


@pytest.mark.skipif(ocr.tool("pdftoppm") is None or ocr.tool("pdfinfo") is None, reason="poppler absent")
def test_pdf_pages_are_previewed_as_images(garage, client, monkeypatch):
    monkeypatch.setattr(ocr, "read", lambda path: (INVOICE, "texte du PDF"))
    pdf = tiny_pdf("Facture GARAGE DES PINS")
    r = client.post("/v/HDJ100/factures", files={"fichier": ("f.pdf", pdf, "application/pdf")})
    detail = client.get(r.headers["location"]).text
    image = r.headers["location"] + "/page/1.png"
    assert image in detail and "/page/2.png" not in detail
    png = client.get(image)
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")
    assert client.get(r.headers["location"] + "/page/9.png").status_code == 404


def test_vat_summary_is_not_a_part():
    assert factures.parse("G\n  Exo 448,00 Pièces              5,00     204,75\n")["lignes"] == []
