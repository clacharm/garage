"""The two lines of the garage side by side: the carnet d'entretien (SQLite, `/v/<veh>/carnet`) and the journal de bord
(Markdown records, `/v/<veh>/journal`), reached from the same pages, searched together; one way to add a vehicle."""

from garage import carnet, recherche, vehicles, workshop


def new_record(client, titre="Turbo qui siffle", texte="Durite de suralimentation fendue côté intercooler."):
    res = client.post("/v/HDJ100/journal", data={"titre": titre, "type": "diagnostic", "date": "2026-11-28"})
    assert res.status_code == 303
    slug = res.headers["location"].split("/")[4]
    saved = client.post(
        f"/v/HDJ100/journal/{slug}",
        data={"titre": titre, "type": "diagnostic", "date": "2026-11-28", "statut": "ouverte", "texte": texte},
    )
    assert saved.status_code == 303
    return slug


def test_both_are_reached_from_home_vehicle_page_and_header(client):
    home = client.get("/").text
    assert 'href="/v/HDJ100/carnet"' in home and 'href="/v/HDJ100/journal"' in home
    page = client.get("/v/HDJ100/").text
    assert 'href="/v/HDJ100/carnet"' in page and 'href="/v/HDJ100/journal"' in page
    journal = client.get("/v/HDJ100/journal").text
    assert "Journal de bord" in journal and 'href="/v/HDJ100/carnet"' in journal  # header and cross link
    book = client.get("/v/HDJ100/carnet").text
    assert "Échéances" in book and 'href="/v/HDJ100/journal"' in book


def test_each_keeps_its_own_data(client, garage):
    slug = new_record(client)
    assert (garage / "HDJ100" / workshop.CARNET / slug / "fiche.md").is_file()
    assert client.get(f"/v/HDJ100/journal/{slug}").status_code == 200
    assert client.get(f"/v/HDJ100/carnet/{slug}").status_code == 404  # the carnet has no such page
    res = client.post(
        "/carnet/entretien/enregistrer",
        data={"vehicule": "HDJ100", "date": "2026-11-30", "km": "312000", "par": "moi", "operations": "Vidange"},
    )
    assert res.status_code == 303
    with carnet.connect(garage) as con:
        assert [e["operations"] for e in carnet.records(con, carnet.KINDS["entretien"], "HDJ100")] == ["Vidange"]
    assert [e.slug for e in workshop.entries(garage / "HDJ100")] == [slug]  # no record added to the journal
    assert "Vidange" in client.get("/v/HDJ100/carnet").text
    assert "Vidange" not in client.get("/v/HDJ100/journal").text


def test_search_everywhere_finds_the_journal_records(client, garage):
    slug = new_record(client)
    html = client.get("/recherche", params={"q": "durite INTERCOOLER"}).text
    assert "Journal de bord" in html and f'href="/v/HDJ100/journal/{slug}"' in html
    assert "<mark>intercooler</mark>" in html
    one = client.get("/v/HDJ100/search", params={"q": "durite"}).text
    assert f'href="/v/HDJ100/journal/{slug}"' in one
    assert client.get("/recherche", params={"q": "carburateur"}).text.count("/journal/") == 0


def test_journal_search_keeps_the_vehicle_and_leaves_shared_folders_out(client, garage):
    new_record(client)
    (garage / "Note" / "_index").mkdir(parents=True)
    (garage / "_Commun" / "_index").mkdir(parents=True)
    workshop.save(garage / "_Commun", workshop.Entry(slug="2026-11-01-durite", titre="Durite", date="2026-11-01"))
    assert [r["vehicule"] for r in recherche.journal(garage, "durite")] == ["HDJ100"]
    assert recherche.journal(garage, "durite", "Note") == []
    assert recherche.journal(garage, "  ") == []


def test_search_everywhere_opens_manual_pages_in_the_reader(client):
    html = client.get("/recherche", params={"q": "cylinder"}).text
    assert "/lecteur?src=" in html and "page=12" in html
    assert 'href="/v/HDJ100/pdf?' not in html


def test_new_vehicle_from_the_app_is_one_of_my_vehicles(client, garage, tmp_path, monkeypatch):
    monkeypatch.setenv("GARAGE_BIBLIOTHEQUE_DB", str(tmp_path / "nowhere.db"))
    res = client.post(
        "/vehicules/nouveau",
        data={"dossier": "Defender", "nom": "Land Rover Defender 110", "marque": "Land Rover", "modele": "Defender"},
    )
    assert res.status_code == 303
    info = vehicles.info(garage / "Defender")
    assert info["possede"] is True and info["marque"] == "Land Rover" and info["modele"] == "Defender"
    assert "Land Rover" in client.get("/modeles").text  # my make, brought forward
    assert client.get("/v/Defender/journal").status_code == 200
    assert client.get("/v/Defender/donnees").status_code == 200
    assert 'value="Land Rover"' in client.get("/v/Defender/donnees").text
