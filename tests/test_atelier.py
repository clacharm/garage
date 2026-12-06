"""The workshop: the built-in PDF reader, the basket of pages set aside, the log book of each vehicle (repairs,
maintenance…) and the editing of my vehicles' own data."""

import io
import tomllib
from urllib.parse import quote

import pytest

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64  # content is not checked, only the type


def reader(src: str, page: int | None = None) -> str:
    url = f"/lecteur?src={quote(src, safe='')}"
    return url + (f"&page={page}" if page else "")


# ---------------------------------------------------------------- reader


def test_reader_page_loads_pdfjs_for_a_known_source(client):
    html = client.get(reader("/v/HDJ100/pdf?path=01_Repair_Manual/Engine manual.pdf", 12)).text
    assert "/static/pdfjs/pdf.min.js" in html
    assert "Mettre de côté" in html
    assert "<title>Engine manual.pdf — Garage</title>" in html  # the file name, decoded
    assert '"page": 12' in html or 'data-page="12"' in html


@pytest.mark.parametrize(
    "src", ["https://evil.example/x.pdf", "javascript:alert(1)", "/reglages", "//evil.example/x", "/v/HDJ100/browse"]
)
def test_reader_refuses_other_sources(client, src):
    assert client.get(reader(src)).status_code == 404


def test_every_pdf_link_goes_through_the_reader(client):
    browse = client.get("/v/HDJ100/browse").text
    assert 'action="/lecteur"' in browse and 'href="/v/HDJ100/pdf?' not in browse  # opened in the reader, at a page
    search = client.get("/v/HDJ100/search", params={"q": "cylinder"}).text
    assert "/lecteur?src=" in search and "page=12" in search
    note = client.get("/v/HDJ100/file", params={"path": "_vehicule/01_Identite_vehicule.md"}).text
    assert "/lecteur?src=" in note


def test_pdfjs_is_served_as_javascript(client):
    res = client.get("/static/pdfjs/pdf.min.js")
    assert res.status_code == 200 and "javascript" in res.headers["content-type"]


# ---------------------------------------------------------------- basket


def set_aside(client, page=37, title="RM616E"):
    return client.post(
        "/api/panier",
        data={"src": "/v/HDJ100/pdf?path=01_Repair_Manual/Engine manual.pdf", "page": str(page), "titre": title},
        files={"image": ("page.png", io.BytesIO(PNG), "image/png")},
    )


def test_set_aside_a_page_then_list_and_remove_it(client, garage):
    res = set_aside(client)
    assert res.status_code == 200 and res.json()["count"] == 1
    item = res.json()["item"]
    assert (garage / "_garage" / "panier" / f"{item['id']}.png").read_bytes() == PNG
    html = client.get("/panier").text
    assert "RM616E" in html and "p. 37" in html and f"/panier/{item['id']}.png" in html
    assert client.get(f"/panier/{item['id']}.png").content == PNG
    assert client.post(f"/panier/{item['id']}/supprimer").status_code == 303
    assert "RM616E" not in client.get("/panier").text


def test_basket_refuses_bad_input(client):
    bad_src = client.post(
        "/api/panier",
        data={"src": "https://evil.example/a.pdf", "page": "1", "titre": "x"},
        files={"image": ("p.png", io.BytesIO(PNG), "image/png")},
    )
    assert bad_src.status_code == 400
    not_png = client.post(
        "/api/panier",
        data={"src": "/v/HDJ100/pdf?path=a.pdf", "page": "1", "titre": "x"},
        files={"image": ("p.png", io.BytesIO(b"<svg onload=alert(1)>"), "image/png")},
    )
    assert not_png.status_code == 400
    assert client.get("/panier/../../etc.png").status_code == 404


# ---------------------------------------------------------------- log book


def new_entry(client, **fields):
    data = {"titre": "Turbo qui siffle", "type": "réparation", "date": "2026-11-28", "km": "245000", **fields}
    return client.post("/v/HDJ100/journal", data=data)


def test_open_a_repair_and_find_it_in_the_log_book(client, garage):
    res = new_entry(client)
    assert res.status_code == 303
    slug = "2026-11-28-turbo-qui-siffle"
    assert res.headers["location"] == f"/v/HDJ100/journal/{slug}/modifier"
    fiche = garage / "HDJ100" / "_vehicule" / "carnet" / slug / "fiche.md"
    meta = tomllib.loads(fiche.read_text(encoding="utf-8").split("+++")[1])
    assert meta == {
        "titre": "Turbo qui siffle",
        "type": "réparation",
        "date": "2026-11-28",
        "km": 245000,
        "statut": "ouverte",
        "cout": 0.0,
    }
    book = client.get("/v/HDJ100/journal").text
    assert "Turbo qui siffle" in book and "245 000 km" in book and "ouverte" in book
    assert "réparation" in client.get("/v/HDJ100/").text.lower()  # the vehicle page links to its log book


def test_edit_a_repair_with_markdown_photos_and_set_aside_pages(client, garage):
    new_entry(client)
    slug = "2026-11-28-turbo-qui-siffle"
    photo = client.post(
        f"/v/HDJ100/journal/{slug}/photo",
        files={"photo": ("durite fendue.JPG", io.BytesIO(b"\xff\xd8jpg"), "image/jpeg")},
    )
    assert photo.status_code == 200
    assert photo.json()["markdown"] == "![durite fendue](images/durite-fendue.jpg)"
    item = set_aside(client).json()["item"]
    inserted = client.post(f"/v/HDJ100/journal/{slug}/panier/{item['id']}")
    snippet = inserted.json()["markdown"]
    assert snippet.startswith(f"![RM616E p. 37](images/page-{item['id']}.png)")
    assert "/lecteur?src=" in snippet and "page=37" in snippet
    body = f"## Symptôme\nSifflement à **2000 tr/min**.\n\n{photo.json()['markdown']}\n\n{snippet}\n"
    saved = client.post(
        f"/v/HDJ100/journal/{slug}",
        data={
            "titre": "Turbo qui siffle",
            "type": "réparation",
            "date": "2026-11-28",
            "km": "245100",
            "statut": "close",
            "cout": "312.50",
            "texte": body,
        },
    )
    assert saved.status_code == 303
    view = client.get(f"/v/HDJ100/journal/{slug}").text
    assert "<h2>Symptôme</h2>" in view and "<b>2000 tr/min</b>" in view
    assert f'src="/v/HDJ100/file?path=_vehicule/carnet/{slug}/images/durite-fendue.jpg"' in view
    assert "312,50 €" in view and "close" in view
    assert client.get(f"/v/HDJ100/file?path=_vehicule/carnet/{slug}/images/durite-fendue.jpg").status_code == 200


def test_preview_renders_markdown_safely(client):
    res = client.post("/api/apercu", data={"veh": "HDJ100", "dossier": "_vehicule", "texte": "# T\n<script>x</script>"})
    assert "<h1>T</h1>" in res.text and "<script>" not in res.text


@pytest.mark.parametrize("slug", ["../../x", "2026-11-28-nope", "2026-11-28-..", "a/b", "2026-11-28-x%2F..%2F.."])
def test_unknown_or_bad_entries_are_404(client, slug):
    assert client.get(f"/v/HDJ100/journal/{quote(slug, safe='')}").status_code == 404


def test_log_book_filters_by_type(client):
    new_entry(client)
    new_entry(client, titre="Vidange", type="entretien", date="2026-10-01")
    only = client.get("/v/HDJ100/journal", params={"type": "entretien"}).text
    assert "Vidange" in only and "Turbo qui siffle" not in only


# ---------------------------------------------------------------- my vehicles' data


def test_edit_the_vehicle_identity(client, garage):
    (garage / "HDJ100" / "vehicule.toml").write_text('nom = "Land Cruiser"\npossede = true\n', encoding="utf-8")
    form = client.get("/v/HDJ100/donnees").text
    assert 'value="Land Cruiser"' in form
    res = client.post(
        "/v/HDJ100/donnees",
        data={"nom": "Toyota Land Cruiser HDJ100", "marque": "Toyota", "annee": "2002", "vin": "JTE…", "km": "245000"},
    )
    assert res.status_code == 303
    data = tomllib.loads((garage / "HDJ100" / "vehicule.toml").read_text(encoding="utf-8"))
    assert data["nom"] == "Toyota Land Cruiser HDJ100" and data["annee"] == 2002 and data["possede"] is True
    assert data["vin"] == "JTE…"


def test_edit_a_personal_note_and_a_table(client, garage):
    rel = "_vehicule/01_Identite_vehicule.md"
    form = client.get("/v/HDJ100/modifier", params={"path": rel}).text
    assert "<textarea" in form and "Land Cruiser" in form
    res = client.post("/v/HDJ100/modifier", data={"path": rel, "texte": "# Identité\n\n- VIN : 123\n"})
    assert res.status_code == 303
    assert (garage / "HDJ100" / rel).read_text(encoding="utf-8") == "# Identité\n\n- VIN : 123\n"
    csv_rel = "_vehicule/02_Historique_entretien.csv"
    (garage / "HDJ100" / csv_rel).write_text("date,km,operation\n", encoding="utf-8")
    grid = client.get("/v/HDJ100/modifier", params={"path": csv_rel}).text
    assert "data-csv" in grid
    client.post("/v/HDJ100/modifier", data={"path": csv_rel, "texte": "date,km,operation\n2026-10-01,240000,vidange\n"})
    assert "vidange" in (garage / "HDJ100" / csv_rel).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "rel", ["01_Repair_Manual/Engine manual.pdf", "_index/bibliotheque.db", "../Autre/x.md", "_vehicule/../../x.md"]
)
def test_only_personal_notes_and_tables_can_be_edited(client, rel):
    assert client.get("/v/HDJ100/modifier", params={"path": rel}).status_code in (403, 404)
    assert client.post("/v/HDJ100/modifier", data={"path": rel, "texte": "x"}).status_code in (403, 404)


def test_reader_has_search_and_page_link(client):
    html = client.get(reader("/v/HDJ100/pdf?path=01_Repair_Manual/Engine manual.pdf", 3)).text
    assert 'id="find"' in html and "Rechercher dans le document" in html
    assert 'id="link"' in html and "Copier le lien" in html


def test_lists_have_a_filter_field(client):
    assert 'class="filter"' in client.get("/v/HDJ100/browse").text


def test_a_set_aside_page_can_be_inserted_as_a_link_only(client, garage):
    new_entry(client)
    slug = "2026-11-28-turbo-qui-siffle"
    item = set_aside(client).json()["item"]
    res = client.post(f"/v/HDJ100/journal/{slug}/panier/{item['id']}", params={"mode": "lien"})
    snippet = res.json()["markdown"]
    assert snippet.startswith("[RM616E p. 37](/lecteur?src=") and "page=37" in snippet
    assert "![" not in snippet
    assert not (garage / "HDJ100" / "_vehicule" / "carnet" / slug / "images" / f"page-{item['id']}.png").exists()


def test_reader_accepts_an_empty_or_odd_page(client):
    src = "/v/HDJ100/pdf?path=01_Repair_Manual/Engine manual.pdf"
    for page in ("", "abc", "0", "-3"):
        res = client.get("/lecteur", params={"src": src, "page": page})
        assert res.status_code == 200 and '"page": 1' in res.text
    assert '"page": 42' in client.get("/lecteur", params={"src": src, "page": " 42 "}).text


def test_reader_loads_the_decoders_and_scrolls_through_pages(client):
    html = client.get(reader("/v/HDJ100/pdf?path=01_Repair_Manual/Engine manual.pdf")).text
    assert 'wasmUrl: "/static/pdfjs/wasm/"' in html  # scanned drawings (CCITT / JBIG2) need it
    assert "IntersectionObserver" in html  # pages one after the other, drawn when they come into view
    for path in (
        "/static/pdfjs/wasm/jbig2.wasm",
        "/static/pdfjs/wasm/openjpeg.wasm",
        "/static/pdfjs/standard_fonts/FoxitFixed.pfb",
    ):
        assert client.get(path).status_code == 200, path


def test_open_in_the_system_viewer(client, garage, monkeypatch):
    from garage import desktop_open

    opened = []
    monkeypatch.setattr(desktop_open, "launch", lambda path: opened.append(path))
    res = client.post("/api/ouvrir-systeme", data={"src": "/v/HDJ100/pdf?path=01_Repair_Manual/Engine manual.pdf"})
    assert res.status_code == 200 and opened[-1] == garage / "HDJ100" / "01_Repair_Manual" / "Engine manual.pdf"
    for bad in ("https://evil.example/a.pdf", "/v/HDJ100/pdf?path=../../x.pdf", "/v/HDJ100/pdf?path=nope.pdf"):
        assert client.post("/api/ouvrir-systeme", data={"src": bad}).status_code == 404
    assert len(opened) == 1
    html = client.get(reader("/v/HDJ100/pdf?path=01_Repair_Manual/Engine manual.pdf")).text
    assert 'id="system"' in html and "Aperçu" in html
