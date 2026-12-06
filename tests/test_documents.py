"""Finding a vehicle's documents: references such as « RM616E p. 1081 » are links to the page, the browse page says
what each document is and opens it at a page, the vehicle page opens a document by its reference."""

import sqlite3
from html import unescape
from urllib.parse import unquote

from garage import markdown, reader, vehicles


def add_documents(garage):
    veh = garage / "HDJ100"
    con = sqlite3.connect(veh / "_index" / "bibliotheque.db")
    con.executemany(
        "INSERT INTO document (family, relpath, filename, lang, pages) VALUES (?, ?, ?, 'EN', ?)",
        [
            (
                "01_Repair_Manual",
                "01_Repair_Manual/EN/FSM Land Cruiser 100 (RM616E, EN).pdf",
                "FSM Land Cruiser 100 (RM616E, EN).pdf",
                2715,
            ),
            (
                "01_Repair_Manual",
                "01_Repair_Manual/A442F/Boite auto A442F (extrait FSM RM616E).pdf",
                "Boite auto A442F (extrait FSM RM616E).pdf",
                68,
            ),
            (
                "04_NCF",
                "04_NCF/NCF258E - New Car Features (VX Europe).pdf",
                "NCF258E - New Car Features (VX Europe).pdf",
                549,
            ),
        ],
    )
    con.commit()
    con.close()
    for rel in (
        "01_Repair_Manual/EN/FSM Land Cruiser 100 (RM616E, EN).pdf",
        "04_NCF/NCF258E - New Car Features (VX Europe).pdf",
    ):
        (veh / rel).parent.mkdir(parents=True, exist_ok=True)
        (veh / rel).write_bytes(b"%PDF-1.4")
    return veh


def test_references_point_to_the_biggest_document_carrying_them(garage):
    refs = vehicles.references(add_documents(garage))
    assert refs["RM616E"] == "01_Repair_Manual/EN/FSM Land Cruiser 100 (RM616E, EN).pdf"  # not the 68-page extract
    assert refs["NCF258E"] == "04_NCF/NCF258E - New Car Features (VX Europe).pdf"


def test_a_reference_with_a_page_becomes_a_link_to_that_page():
    refs = {"RM616E": "01_Repair_Manual/EN/FSM.pdf", "NCF258E": "04_NCF/NCF258E.pdf"}
    html = markdown.to_html(
        "Voir **RM616E p. 1081** puis la procédure (NCF258E, p. 266) ; RM999X p. 3 inconnu.", "HDJ100", "_fiches", refs
    )
    fsm = reader.url(reader.vehicle_pdf("HDJ100", "01_Repair_Manual/EN/FSM.pdf"), 1081)
    ncf = reader.url(reader.vehicle_pdf("HDJ100", "04_NCF/NCF258E.pdf"), 266)
    assert fsm.replace("&", "&amp;") in html and ncf.replace("&", "&amp;") in html
    assert "RM999X p. 3" in html and "RM999X</a>" not in html
    plain = markdown.to_html("Le RM616E complet.", "HDJ100", "_fiches", refs)
    assert reader.url(reader.vehicle_pdf("HDJ100", "01_Repair_Manual/EN/FSM.pdf")).replace("&", "&amp;") in plain


def test_records_and_notes_link_the_references(client, garage):
    add_documents(garage)
    note = garage / "HDJ100" / "_fiches" / "Chauffage.md"
    note.write_text("# Chauffage\n\nServomoteur : RM616E p. 1081.\n", encoding="utf-8")
    html = unquote(unquote(unescape(client.get("/v/HDJ100/file", params={"path": "_fiches/Chauffage.md"}).text)))
    assert "FSM Land Cruiser 100 (RM616E, EN).pdf&page=1081" in html


def test_browse_names_the_families_and_opens_at_a_page(client, garage):
    add_documents(garage)
    html = client.get("/v/HDJ100/browse").text
    assert "Manuels de réparation" in html and "Nouveautés du modèle (NCF)" in html
    assert "2715 p." in html
    assert 'name="page"' in html and 'action="/lecteur"' in html


def test_vehicle_page_opens_a_document_by_its_reference(client, garage):
    add_documents(garage)
    html = client.get("/v/HDJ100/").text
    assert 'action="/v/HDJ100/ouvrir"' in html and "<datalist" in html and "RM616E" in html
    res = client.get("/v/HDJ100/ouvrir", params={"doc": "RM616E", "page": "1081"})
    assert res.status_code == 303
    assert unquote(unquote(res.headers["location"])).endswith("FSM Land Cruiser 100 (RM616E, EN).pdf&page=1081")
    by_name = client.get("/v/HDJ100/ouvrir", params={"doc": "NCF258E - New Car Features (VX Europe).pdf"})
    assert by_name.status_code == 303
    assert client.get("/v/HDJ100/ouvrir", params={"doc": "inconnu"}).status_code == 404
