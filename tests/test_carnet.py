import sqlite3

import pytest

from garage import carnet

SEED = """
[[contact]]
categorie = "entreprise"
nom = "Garage du Centre"
adresse = "Martigues (13)"
a_verifier = ["téléphone"]

[[contact]]
categorie = "inconnue"
nom = "Sans catégorie"

[[materiel]]
vehicule = "HDJ100"
nom = "Tente de toit"
prix = 2300
statut = "envisagé"

[[piece_a_trouver]]
vehicule = "HDJ100"
piece = "Capteur de pédale"
docs = ["SFI.pdf p. 1"]

[[a_faire]]
vehicule = "HDJ100"
priorite = "haute"
texte = "Vérifier le SRS"
"""


@pytest.fixture
def filled(garage):
    (garage / "_carnet").mkdir()
    (garage / "_carnet" / "carnet-initial.toml").write_text(SEED, encoding="utf-8")
    own = garage / "HDJ100" / "_vehicule"
    (own / "04_References_montees.csv").write_text(
        "systeme,piece,ref_toyota,ref_equivalent,marque,date_pose,km_pose,fournisseur,source_1,source_2,notes\n"
        "Freinage,EXEMPLE plaquettes,04465-xxxxx,,,,,,EPC,,ligne d'exemple\n"
        "Echappement,FAP,1731LN,CAD10070,PSA,,,,Autodoc,,\n",
        encoding="utf-8",
    )
    (own / "02_Historique_entretien.csv").write_text(
        "date,km,operation,pieces_refs,quantite,cout_eur,atelier,source_doc,notes\n"
        "2026-01-01,000000,EXEMPLE - vidange,,1,0,Soi-meme,,ligne d'exemple a supprimer\n"
        "2026-03-02,251000,Vidange moteur,90915-YZZJ1,1,45.5,Soi-meme,,\n",
        encoding="utf-8",
    )
    with open(own / "01_Identite_vehicule.md", "a", encoding="utf-8") as fh:
        fh.write(
            "\n| Champ | Valeur |\n|---|---|\n| VIN | **JTEHC05J500012345** *(confirmé par le devis)* |\n"
            "| Immatriculation | AB-123-CD |\n"
        )
    (garage / "_Commun_Mecanique_Logiciel" / "_index").mkdir(parents=True)
    (garage / "_Commun_Mecanique_Logiciel" / "_index" / "nom.txt").write_text("Commun Mécanique et Logiciel\n")
    return garage


def test_first_opening_imports_the_seed_and_the_vehicle_files(filled):
    with carnet.connect(filled) as con:
        names = [c["nom"] for c in carnet.search_contacts(con)]
        assert names == ["Sans catégorie", "Garage du Centre"]  # unknown category -> contact, listed by category
        dtc = carnet.search_contacts(con, "martigues")[0]
        assert dtc["a_verifier"] == "téléphone"
        parts = carnet.records(con, carnet.KINDS["piece"], "HDJ100")
        assert [(p["libelle"], p["statut"]) for p in parts] == [
            ("Capteur de pédale", "à trouver"),
            ("FAP", "référence"),
        ]
        work = carnet.records(con, carnet.KINDS["entretien"], "HDJ100")
        assert len(work) == 1 and work[0]["km"] == 251000 and work[0]["par"] == "moi" and work[0]["cout"] == 45.5
        assert carnet.sheet(con, "HDJ100")["vin"] == "JTEHC05J500012345"
        assert carnet.notes(con)[0]["texte"] == "Vérifier le SRS"
        assert carnet.summary(con, "HDJ100")["km"]["km"] == 251000
    # imported once: opening again adds nothing
    with carnet.connect(filled) as con:
        assert len(carnet.search_contacts(con)) == 2


def test_dropbox_friendly_journal(filled):
    with carnet.connect(filled) as con:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert sorted(p.name for p in (filled / "_carnet").iterdir()) == ["carnet-initial.toml", "carnet.db"]


def test_clean_reports_bad_values():
    kind = carnet.KINDS["entretien"]
    form = {"date": "2026-10-24", "par": "moi", "operations": "Vidange", "km": "251 300", "cout": "45,50 €"}
    values = carnet.clean(kind, form)
    assert values["km"] == 251300 and values["cout"] == 45.5
    with pytest.raises(carnet.Invalid, match="Kilométrage"):
        carnet.clean(kind, {**form, "km": "beaucoup"})
    with pytest.raises(carnet.Invalid, match="Opérations"):
        carnet.clean(kind, {**form, "operations": " "})
    with pytest.raises(carnet.Invalid, match="Fait par"):
        carnet.clean(kind, {**form, "par": "voisin"})


def test_home_shows_vehicles_common_docs_and_reminders(filled, client):
    html = client.get("/").text
    assert "📚 Commun Mécanique et Logiciel" in html and "Vérifier le SRS" in html
    assert "251 000 km" in html and "1 pièce à trouver" in html
    assert client.get("/v/_Commun_Mecanique_Logiciel/carnet").status_code == 404


def test_maintenance_round_trip(filled, client):
    page = client.get("/v/HDJ100/carnet").text
    assert "Vidange moteur" in page and "Tente de toit" in page and "JTEHC05J500012345" in page
    form = {
        "vehicule": "HDJ100",
        "retour": "/v/HDJ100/carnet",
        "date": "2026-10-20",
        "km": "252000",
        "par": "garage",
        "contact_id": "1",
        "operations": "Courroie",
        "cout": "320",
    }
    r = client.post("/carnet/entretien/enregistrer", data=form)
    assert r.status_code == 303 and r.headers["location"] == "/v/HDJ100/carnet"
    page = client.get("/v/HDJ100/carnet").text
    assert "Courroie" in page and "Garage du Centre" in page and "252 000 km" in page
    bad = client.post("/carnet/entretien/enregistrer", data={**form, "km": "x"})
    assert bad.status_code == 200 and "valeur incorrecte" in bad.text


def test_contact_edit_delete_and_safe_redirect(filled, client):
    r = client.post(
        "/carnet/contact/enregistrer", data={"categorie": "casse", "nom": "GAPA 4x4", "retour": "//evil.example"}
    )
    assert r.headers["location"] == "/"
    assert "GAPA 4x4" in client.get("/adresses", params={"categorie": "casse"}).text
    with carnet.connect(filled) as con:
        gapa = carnet.search_contacts(con, "GAPA")[0]["id"]
    assert "GAPA 4x4" in client.get(f"/carnet/contact/{gapa}").text
    client.post(f"/carnet/contact/{gapa}/supprimer", data={"retour": "/adresses"})
    assert "GAPA" not in client.get("/adresses").text


def test_reminder_toggle_and_general_note(filled, client):
    client.post(
        "/carnet/note/enregistrer", data={"texte": "Assurance à renouveler", "priorite": "normale", "retour": "/"}
    )
    with carnet.connect(filled) as con:
        note = next(n for n in carnet.notes(con) if n["texte"] == "Assurance à renouveler")
    assert note["vehicule"] is None
    client.post(f"/carnet/note/{note['id']}/basculer", data={"retour": "/pense-bete"})
    page = client.get("/pense-bete").text
    assert "Fait (1)" in page and "Assurance à renouveler" in page
    with carnet.connect(filled) as con:
        assert all(n["texte"] != "Assurance à renouveler" for n in carnet.notes(con))


def test_unknown_vehicle_or_kind(filled, client):
    assert client.get("/carnet/entretien/nouveau", params={"vehicule": "Inconnu"}).status_code == 404
    assert client.get("/carnet/fiche/nouveau").status_code == 404
    assert client.get("/carnet/rien/1").status_code == 404


def test_sheet_form(filled, client):
    r = client.post("/v/HDJ100/fiche", data={"immatriculation": "AB-123-CD", "achat_km": "180000"})
    assert r.status_code == 303
    assert "180 000 km" in client.get("/v/HDJ100/carnet").text


def test_schema_has_a_table_per_kind(tmp_path):
    con = sqlite3.connect(":memory:")
    con.executescript(carnet._schema())
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert set(carnet.KINDS) | {"meta"} <= tables


# ---------------------------------------------------------------- 0.3.0: deadlines, part lines, costs


def test_deadline_states():
    from datetime import date

    today = date(2026, 10, 24)
    rule = {"tous_les_km": 10000, "tous_les_mois": 12, "derniere_date": "2025-10-01", "dernier_km": 240000}
    late = carnet.deadline_state(rule, 245000, today)
    assert late["etat"] == "dépassée" and late["prochaine_date"] == "2026-10-01" and late["prochain_km"] == 250000
    soon = carnet.deadline_state({**rule, "derniere_date": "2026-01-01"}, 249500, today)
    assert soon["etat"] == "bientôt" and soon["km_restants"] == 500
    fine = carnet.deadline_state({**rule, "derniere_date": "2026-06-01"}, 241000, today)
    assert fine["etat"] == "ok"
    assert (
        carnet.deadline_state({**rule, "derniere_date": None, "dernier_km": None}, 241000, today)["etat"] == "inconnue"
    )
    assert carnet.add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert carnet.add_months(date(2027, 11, 30), 3) == date(2028, 2, 29)


def test_deadline_needs_an_interval():
    with pytest.raises(carnet.Invalid, match="intervalle"):
        carnet.clean(carnet.KINDS["echeance"], {"nom": "Vidange moteur"})


def test_maintenance_with_parts_covers_a_deadline(filled, client):
    client.post(
        "/carnet/echeance/enregistrer",
        data={
            "vehicule": "HDJ100",
            "nom": "Vidange moteur",
            "tous_les_km": "10000",
            "tous_les_mois": "12",
            "derniere_date": "2025-01-10",
            "dernier_km": "240000",
            "retour": "/v/HDJ100/carnet",
        },
    )
    assert "dépassée" in client.get("/").text  # 2025-01-10 + 12 months, and 251 000 km > 250 000
    with carnet.connect(filled) as con:
        rule = carnet.records(con, carnet.KINDS["echeance"], "HDJ100")[0]["id"]
    form = {
        "vehicule": "HDJ100",
        "retour": "/v/HDJ100/carnet",
        "date": "2026-10-20",
        "km": "252000",
        "par": "moi",
        "operations": "Vidange",
        "couvre": str(rule),
        "ligne_ref": ["90915-YZZJ1", "", ""],
        "ligne_libelle": ["Filtre à huile", "Huile 15W40", ""],
        "ligne_quantite": ["1", "8", ""],
        "ligne_prix": ["12,50", "6", ""],
    }
    assert client.post("/carnet/entretien/enregistrer", data=form).status_code == 303
    with carnet.connect(filled) as con:
        work = next(e for e in carnet.records(con, carnet.KINDS["entretien"], "HDJ100") if e["operations"] == "Vidange")
        assert [(line["libelle"], line["quantite"], line["prix"]) for line in carnet.lines(con, work["id"])] == [
            ("Filtre à huile", 1.0, 12.5),
            ("Huile 15W40", 8.0, 6.0),
        ]
        d = carnet.deadlines(con, "HDJ100")[0]
        assert d["derniere_date"] == "2026-10-20" and d["dernier_km"] == 252000 and d["etat"] == "ok"
        assert carnet.costs(con, "HDJ100")[0] == {
            "an": "2026",
            "garage": 0.0,
            "moi": 106.0,
            "materiel": 0.0,
            "total": 106.0,
        }
    page = client.get("/v/HDJ100/carnet").text
    assert "Filtre à huile" in page and "60,5 €" in page  # no total cost: the parts, 12.5 + 8 × 6
    bad = client.post("/carnet/entretien/enregistrer", data={**form, "ligne_prix": ["douze", "", ""]})
    assert bad.status_code == 200 and "Pièce 1 : prix incorrect" in bad.text and "Huile 15W40" in bad.text
    edit = client.get(f"/carnet/entretien/{work['id']}").text
    assert 'value="Huile 15W40"' in edit


def test_upgrade_from_a_0_2_0_carnet(garage):
    (garage / "_carnet").mkdir()
    con = sqlite3.connect(garage / "_carnet" / "carnet.db")
    con.executescript(
        "CREATE TABLE entretien (id INTEGER PRIMARY KEY, vehicule TEXT NOT NULL, date TEXT, km INTEGER, par TEXT,"
        " contact_id INTEGER, operations TEXT, pieces TEXT, cout REAL, notes TEXT, cree_le TEXT, modifie_le TEXT);"
        "CREATE TABLE meta (cle TEXT PRIMARY KEY, valeur TEXT); INSERT INTO meta VALUES ('import', 'fait');"
        "INSERT INTO entretien (vehicule, date, par, operations, pieces) VALUES"
        " ('HDJ100', '2026-05-01', 'moi', 'Freins', 'AB-12 — Plaquettes — 1 — 40\nDisque');"
    )
    con.commit()
    con.close()
    with carnet.connect(garage) as con:
        assert [(x["ref"], x["libelle"], x["prix"]) for x in carnet.lines(con, 1)] == [
            ("AB-12", "Plaquettes", 40.0),
            ("Disque", None, None),
        ]
        assert con.execute("SELECT pieces FROM entretien").fetchone()[0] is None
        assert carnet.records(con, carnet.KINDS["echeance"], "HDJ100") == []
