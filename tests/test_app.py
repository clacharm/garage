from urllib.parse import quote


def test_home_lists_only_vehicles(client):
    html = client.get("/").text
    assert "HDJ100" in html and "/v/Autre/" not in html
    assert "1 documents" in html and "1 pièces EPC" in html


def test_unknown_vehicle_is_404(client):
    assert client.get("/v/Inconnu/").status_code == 404
    assert client.get("/v/..%2F/").status_code == 404


def test_vehicle_page_shows_sheet_and_blocks_script_links(client):
    html = client.get("/v/HDJ100/").text
    assert "Land Cruiser" in html
    assert "javascript:" not in html  # the label stays, the link goes
    from garage import reader

    assert reader.url(reader.vehicle_pdf("HDJ100", "01_Repair_Manual/Engine manual.pdf")).replace("&", "&amp;") in html
    assert "Couple de serrage" in html


def test_search_highlights_and_escapes_the_indexed_text(client):
    html = client.get("/v/HDJ100/search", params={"q": "cylinder"}).text
    assert "<mark>cylinder</mark>" in html
    assert "<b>" not in html.split('class="snip"')[1].split("</div>")[0]  # the page's own markup is escaped
    assert "&lt;b&gt;" in html
    assert "/lecteur?src=" in html and "page=12" in html  # opens in the built-in reader at the right page


def test_search_filters_and_bad_query(client):
    assert "0 résultat" in client.get("/v/HDJ100/search", params={"q": "cylinder", "langue": "FR"}).text
    assert "Requête invalide" in client.get("/v/HDJ100/search", params={"q": '"'}).text


def test_empty_search_goes_back_to_the_vehicle(client):
    r = client.get("/v/HDJ100/search", params={"q": " "})
    assert r.status_code == 307 and r.headers["location"] == "/v/HDJ100/"


def test_epc_search(client):
    html = client.get("/v/HDJ100/epc", params={"q": "alternator"}).text
    assert "27060-17010" in html and "1 résultat" in html


def test_browse_pairs_english_and_french(client):
    html = client.get("/v/HDJ100/browse").text
    assert (
        "/duo?en=01_Repair_Manual%2FEngine%20manual.pdf&fr=_traductions_FR%2F01_Repair_Manual%2FEngine%20manual%20%28FR%29.pdf"
        in html
    )


def test_duo_reports_a_missing_side(client):
    html = client.get("/v/HDJ100/duo", params={"en": "01_Repair_Manual/Engine manual.pdf", "fr": "nope.pdf"}).text
    assert "FR indisponible" in html and "Engine manual.pdf" in html


def test_files_are_served_only_inside_the_vehicle(client):
    ok = client.get("/v/HDJ100/pdf", params={"path": "01_Repair_Manual/Engine manual.pdf"})
    assert ok.status_code == 200 and ok.headers["content-type"] == "application/pdf"
    for bad in ("../../Autre", "../HDJ100/../../x", quote("/etc/passwd"), ".secret.pdf"):
        assert client.get("/v/HDJ100/file", params={"path": bad}).status_code == 404
    assert client.get("/v/HDJ100/file", params={"path": "_index/bibliotheque.db"}).status_code == 415


def test_markdown_note_page(client):
    html = client.get("/v/HDJ100/file", params={"path": "_fiches/Couple_de_serrage.md"}).text
    assert "<table>" in html and "<h1>Couples</h1>" in html


def test_health(client, garage):
    from garage import __version__

    assert client.get("/api/health").json() == {
        "ok": True,
        "version": __version__,
        "data_dir": str(garage),
        "vehicles": ["HDJ100"],
    }
    assert f"Garage {__version__}" in client.get("/").text


def test_shared_documentation_is_apart_from_the_vehicles(client, garage):
    shared = garage / "_Commun_Mecanique_Logiciel"
    (shared / "_index").mkdir(parents=True)
    (shared / "README.md").write_text(
        "# Commun — Mécanique auto & logiciels (indépendant des marques)\n\nTexte.\n", encoding="utf-8"
    )
    html = client.get("/").text
    mine, common = html.split("Documentation commune")
    assert "HDJ100" in mine and "Commun" not in mine
    assert "📚 Commun — Mécanique auto &amp; logiciels" in common
    assert "_Commun_Mecanique_Logiciel</a>" not in html  # the folder name is not the label
    page = client.get("/v/_Commun_Mecanique_Logiciel/").text
    assert "Commun — Mécanique auto &amp; logiciels" in page
    assert "<title>Commun — Mécanique auto &amp; logiciels</title>" in page


def test_label_without_readme_is_readable(garage):
    from garage import vehicles

    (garage / "_Outils_divers" / "_index").mkdir(parents=True)
    assert vehicles.label(garage, "_Outils_divers") == "Outils divers"
    assert vehicles.label(garage, "HDJ100") == "HDJ100"


def test_errors_are_pages_with_a_way_back(client):
    res = client.get("/v/Inconnu/", headers={"accept": "text/html"})
    assert res.status_code == 404 and "text/html" in res.headers["content-type"]
    assert "Retour" in res.text and "history.back()" in res.text and 'href="/"' in res.text
    bad = client.get("/v/HDJ100/ouvrir", params={"doc": "x", "page": "y"}, headers={"accept": "text/html"})
    assert "text/html" in bad.headers["content-type"] and "Retour" in bad.text
    api = client.get("/bibliotheque/fichier/abc", headers={"accept": "application/json"})
    assert api.headers["content-type"].startswith("application/json")


def test_every_page_has_a_back_button(client):
    html = client.get("/v/HDJ100/").text
    assert 'id="back"' in html and "history.back()" in html
