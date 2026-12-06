"""A new vehicle folder with the standard structure of the garage: the document families, `_index` (the parts schema
and an empty full-text index, so that the vehicle is listed at once), `_fiches`, `_traductions_FR`, `_vehicule` with
its identity sheet and templates, and `vehicule.toml` (one of my vehicles, `possede = true`).

The maintenance history, the fitted parts and the mileage live in the carnet (`_carnet/carnet.db`), so the CSV
templates of the old `_vehicule/` folders are not created any more. The scripts are not copied either: they live in
this repository (`outils/`) and take the folder of the vehicle. Used by the app (« Ajouter un véhicule ») and by
`outils/new_vehicle.py`.
"""

import json
import re
import shutil
import sqlite3
from pathlib import Path

from garage.indexing import INDEX_TABLES

SCHEMA = Path(__file__).with_name("schema.sql")  # parts and knowledge base, the same in every vehicle
FAMILIES = {
    "01_Repair_Manual": "Manuel d'atelier / de réparation (RM), sections, suppléments.",
    "02_Engine": "Moteur (mécanique, injection, turbo, distribution).",
    "03_EWD": "Schémas électriques (Electrical Wiring Diagram), connecteurs.",
    "04_NCF": "New Car Features / descriptifs de fonctionnement.",
    "05_EPC": "Catalogue de pièces (vues éclatées, références).",
    "06_TSB": "Bulletins techniques / rappels.",
    "07_Diagnostics": "Manuels de diagnostic, codes défaut (DTC).",
    "08_Body": "Carrosserie / collision.",
    "09_Owner": "Manuel utilisateur / carnet d'entretien.",
    "10_Accessories": "Accessoires et équipements ajoutés.",
    "11_Suppliers": "Documentation fournisseurs / équipementiers.",
    "12_Community": "Documentation communautaire fiable.",
}
FOLDER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
IDENTITY_ROWS = (  # label, key of `identity`
    ("Marque / modèle", "nom"),
    ("VIN", "vin"),
    ("Motorisation", "moteur"),
    ("Boîte de vitesses", None),
    ("Finition / options", None),
    ("Marché / homologation", None),
    ("Année", "annee"),
    ("1re mise en circulation", None),
    ("Immatriculation", "immatriculation"),
    ("Date d'achat / km", "achat"),
)
TOML_KEYS = (  # key of `identity` -> key of vehicule.toml (the fields of the « Identité du véhicule » page)
    ("marque", "marque"),
    ("modele", "modele"),
    ("annee", "annee"),
    ("moteur", "motorisation"),
    ("vin", "vin"),
    ("immatriculation", "immatriculation"),
    ("achat_date", "date_achat"),
)


class Refused(ValueError):
    """The vehicle cannot be created (message in French for the person)."""


def check_folder(root: Path, folder: str) -> Path:
    if not FOLDER_NAME.match(folder):
        raise Refused(
            "Nom de dossier : lettres sans accent, chiffres, - ou _, 40 caractères au plus, sans espace "
            "et sans _ au début (réservé à la documentation commune). Exemple : Defender."
        )
    target = root / folder
    if root.is_dir() and any(p.name.lower() == folder.lower() for p in root.iterdir()):
        raise Refused(f"Le dossier {folder} existe déjà.")
    return target


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def identity_sheet(name: str, identity: dict) -> str:
    rows = [f"| {label} | {identity.get(key) or '…' if key else '…'} |" for label, key in IDENTITY_ROWS]
    return (
        f"# Carte d'identité — {name}\n\n| Champ | Valeur |\n|---|---|\n" + "\n".join(rows) + "\n\n"
        "## Plaque / codes relevés\n- …\n"
    )


def vehicle_toml(name: str, identity: dict) -> str:
    """`vehicule.toml`: what the Constructeurs page, the assistant and « Identité du véhicule » read."""
    lines = ["# Véhicule du garage", f"nom = {json.dumps(name, ensure_ascii=False)}", "possede = true"]
    for key, toml_key in TOML_KEYS:
        value = str(identity.get(key) or "").strip()
        if value:
            shown = value if toml_key == "annee" and value.isdigit() else json.dumps(value, ensure_ascii=False)
            lines.append(f"{toml_key} = {shown}")
    if not identity.get("marque"):
        lines.append('# marque = ""')
    lines.append("# codes = []")
    return "\n".join(lines) + "\n"


def build(root: Path, folder: str, name: str, identity: dict | None = None) -> Path:
    """Create `root/folder` for the vehicle `name`.

    `identity` may give marque, modele, vin, immatriculation, annee, moteur, achat_date, and achat (« date / km »,
    for the identity sheet)."""
    target = check_folder(root, folder)
    identity = {**(identity or {}), "nom": name}
    for family, about in FAMILIES.items():
        _write(
            target / family / "README.md",
            f"# {family}\n\n{about}\n\n*(vide — ajouter les documents depuis la page du véhicule dans l'application, "
            "ou les déposer ici puis lancer, depuis le dépôt garage, "
            "`uv run python outils/build_index.py <dossier du véhicule>`)*\n",
        )
    for sub in ("_fiches", "_traductions_FR", "_vehicule/Factures", "_vehicule/Devis_Factures", "_vehicule/Photos"):
        (target / sub).mkdir(parents=True, exist_ok=True)
    index = target / "_index"
    index.mkdir(parents=True, exist_ok=True)
    _write(index / "nom.txt", name + "\n")
    shutil.copy2(SCHEMA, index / "schema.sql")
    con = sqlite3.connect(index / "bibliotheque.db")
    con.executescript(INDEX_TABLES)
    con.close()
    _write(
        index / "README.md",
        "# _index\n\n- `nom.txt` : nom affiché dans l'application.\n"
        "- `INVENTAIRE.md` / `inventaire.csv` : tous les PDF (`outils/inventory.py` du dépôt garage).\n"
        "- `bibliotheque.db` : catalogue + FTS5 (`outils/build_index.py` du dépôt garage).\n"
        "- `schema.sql` : base pièces/connaissances.\n",
    )
    _write(target / "vehicule.toml", vehicle_toml(name, identity))
    _write(
        target / "README.md",
        f"# {name}\n\nBibliothèque documentaire de **{name}**, même structure que les autres véhicules du garage.\n\n"
        "## Recherche et carnet\n- Application Garage (recherche plein texte, pièces, lecture FR/EN, carnet "
        "d'entretien, journal de bord).\n- Terminal, depuis le dépôt garage : "
        '`uv run python outils/recherche.py <dossier du véhicule> "<terme>"`\n\n## Familles\n'
        + "\n".join(f"- `{f}` — {about}" for f, about in FAMILIES.items())
        + "\n\n## Méta\n- `vehicule.toml` : identité (marque, modèle, codes…), modifiable dans l'application.\n"
        "- `_vehicule/` : identité, réparations, check-lists, factures, photos, journal de bord (`carnet/`) ; le "
        "carnet d'entretien est dans l'application.\n- `_fiches/` : fiches techniques par système (sourcées).\n"
        "- `_index/` : nom affiché (`nom.txt`), base SQLite de recherche plein texte.\n"
        "- Scripts : dépôt garage, dossier `outils/`. Après ajout de PDF : `outils/build_index.py <dossier du "
        "véhicule>` puis `outils/inventory.py <dossier du véhicule>`.\n\n"
        "> Construire par **copie** (ne rien supprimer des sources). Contenu **sourcé** (anti-invention).\n",
    )
    _write(
        target / "_fiches" / "README.md",
        "# _fiches — Fiches techniques par système\n\nContenu **sourcé** uniquement (`famille/fichier p.N`). "
        "Manques = *« à sourcer »*, jamais inventés.\n",
    )
    _write(
        target / "_traductions_FR" / "README.md",
        "# _traductions_FR — Versions françaises\n\nLes **traductions FR** vont ici (miroir des familles). "
        "Les **originaux restent dans les familles**.\n",
    )
    own = target / "_vehicule"
    _write(own / "01_Identite_vehicule.md", identity_sheet(name, identity))
    _write(
        own / "03_Reparations.md",
        "# Réparations / pannes\n\n## AAAA-MM-JJ — (titre) — … km\n- Symptôme : …\n- Diagnostic : …\n"
        "- Cause : …\n- Réparation : …\n- Pièces : …\n- Coût / atelier : …\n",
    )
    _write(
        own / "06_Checklist_revision.md",
        "# Check-list révision\n\n> Reporter les intervalles du carnet constructeur (ne pas inventer).\n\n"
        "- [ ] Vidange moteur + filtre\n- [ ] Filtres (air, carburant, habitacle)\n- [ ] Niveaux\n"
        "- [ ] Freins\n- [ ] Pneus\n- [ ] Courroies\n- [ ] Liquides (frein, refroidissement)\n",
    )
    _write(
        own / "07_Checklist_voyage.md",
        "# Check-list voyage\n\n- [ ] Révision à jour\n- [ ] Niveaux + appoints\n- [ ] Pneus + secours\n"
        "- [ ] Outillage\n- [ ] Pièces de secours\n- [ ] Papiers\n",
    )
    _write(
        own / "README.md",
        f"# _vehicule — Documentation personnelle ({name})\n\nIdentité, réparations, check-lists ; dossiers "
        "`Factures/`, `Devis_Factures/` et `Photos/` ; journal de bord dans `carnet/`. Entretiens, pièces, "
        "kilométrage : dans le carnet d'entretien de l'application.\n",
    )
    return target
