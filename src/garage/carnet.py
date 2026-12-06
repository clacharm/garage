"""The carnet: addresses, vehicle sheets, maintenance, mileage, parts and equipment, in `_carnet/carnet.db`.

The base sits in the Dropbox data folder so that every machine sees the same carnet. Dropbox syncs whole files: the
journal stays in the database file (journal_mode=DELETE, no -wal/-shm files beside it) and a connection lives for one
request only. The carnet must not be edited on two machines at the same time.

Every kind of record is described once in KINDS; the tables, the forms and the lists are built from it.
"""

import csv
import re
import sqlite3
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from garage import factures

FOLDER = "_carnet"
DB_NAME = "carnet.db"
SEED = "carnet-initial.toml"
VEHICLE_FOLDER = "_vehicule"


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    type: str = "text"  # text, textarea, int, real, date, select, contact, vehicle, bool, facture (hidden link)
    choices: tuple[str, ...] = ()
    required: bool = False


@dataclass(frozen=True)
class Kind:
    name: str
    title: str
    fields: tuple[Field, ...]
    per_vehicle: bool = True
    order: str = "id DESC"
    columns: tuple[str, ...] = field(default=())  # shown in the lists


CONTACT_CATEGORIES = ("garage", "entreprise", "casse", "marque", "contact")
PART_STATUS = ("à trouver", "commandée", "trouvée", "posée", "référence")
GEAR_STATUS = ("envisagé", "à choisir", "à trouver", "prévu", "en attente", "commandé", "posé")
PRIORITIES = ("haute", "normale", "basse")

KINDS = {
    k.name: k
    for k in (
        Kind(
            "contact",
            "Adresse",
            (
                Field("categorie", "Catégorie", "select", CONTACT_CATEGORIES, required=True),
                Field("nom", "Nom", required=True),
                Field("activite", "Activité", "textarea"),
                Field("telephone", "Téléphone"),
                Field("email", "E-mail"),
                Field("adresse", "Adresse", "textarea"),
                Field("web", "Site web"),
                Field("vehicules", "Véhicules concernés"),
                Field("notes", "Notes", "textarea"),
                Field("a_verifier", "À vérifier"),
            ),
            per_vehicle=False,
            order="categorie, nom COLLATE NOCASE",
            columns=("nom", "activite", "telephone", "adresse"),
        ),
        Kind(
            "entretien",
            "Entretien",
            (
                Field("date", "Date", "date", required=True),
                Field("km", "Kilométrage", "int"),
                Field("par", "Fait par", "select", ("moi", "garage"), required=True),
                Field("contact_id", "Garage / atelier", "contact"),
                Field("operations", "Opérations", "textarea", required=True),
                Field("cout", "Coût total (€)", "real"),
                Field("notes", "Notes", "textarea"),
                Field("facture_id", "Facture", "facture"),
            ),
            order="date DESC, km DESC",
            columns=("date", "km", "par", "operations", "cout"),
        ),
        Kind(
            "releve",
            "Relevé de kilométrage",
            (
                Field("date", "Date", "date", required=True),
                Field("km", "Kilométrage", "int", required=True),
                Field("notes", "Notes"),
            ),
            order="date DESC, km DESC",
            columns=("date", "km", "notes"),
        ),
        Kind(
            "piece",
            "Pièce",
            (
                Field("libelle", "Pièce", required=True),
                Field("statut", "Statut", "select", PART_STATUS, required=True),
                Field("systeme", "Système"),
                Field("ref", "Référence d'origine"),
                Field("ref_equivalent", "Références équivalentes", "textarea"),
                Field("marque", "Marque"),
                Field("fournisseur", "Fournisseur"),
                Field("prix", "Prix (€)", "real"),
                Field("date_pose", "Posée le", "date"),
                Field("km_pose", "Posée à (km)", "int"),
                Field("docs", "Documentation", "textarea"),
                Field("notes", "Notes", "textarea"),
            ),
            order="CASE statut WHEN 'à trouver' THEN 0 WHEN 'commandée' THEN 1 WHEN 'trouvée' THEN 2"
            " WHEN 'posée' THEN 3 ELSE 4 END, systeme, libelle COLLATE NOCASE",
            columns=("libelle", "statut", "systeme", "ref"),
        ),
        Kind(
            "materiel",
            "Matériel",
            (
                Field("nom", "Matériel", required=True),
                Field("statut", "Statut", "select", GEAR_STATUS, required=True),
                Field("marque", "Marque"),
                Field("prix", "Prix (€)", "real"),
                Field("fournisseur", "Fournisseur"),
                Field("notes", "Notes", "textarea"),
            ),
            order="CASE statut WHEN 'posé' THEN 1 ELSE 0 END, nom COLLATE NOCASE",
            columns=("nom", "statut", "marque", "prix"),
        ),
        Kind(
            "echeance",
            "Échéance",
            (
                Field("nom", "Échéance (vidange, distribution, contrôle technique…)", required=True),
                Field("tous_les_km", "Tous les … km", "int"),
                Field("tous_les_mois", "Tous les … mois", "int"),
                Field("derniere_date", "Fait la dernière fois le", "date"),
                Field("dernier_km", "… à (km)", "int"),
                Field("notes", "Notes (source de l'intervalle, produit…)", "textarea"),
            ),
            order="nom COLLATE NOCASE",
            columns=("nom", "tous_les_km", "tous_les_mois"),
        ),
        Kind(
            "note",
            "Pense-bête",
            (
                Field("texte", "À faire / à ne pas oublier", required=True),
                Field("vehicule", "Véhicule (vide : général)", "vehicle"),
                Field("priorite", "Priorité", "select", PRIORITIES, required=True),
                Field("echeance", "Pour le", "date"),
                Field("notes", "Notes", "textarea"),
                Field("fait", "Fait", "bool"),
            ),
            per_vehicle=False,
            order="fait, CASE priorite WHEN 'haute' THEN 0 WHEN 'normale' THEN 1 ELSE 2 END,"
            " echeance IS NULL, echeance, id",
            columns=("texte", "vehicule", "priorite", "echeance"),
        ),
        Kind(
            "fiche",
            "Fiche du véhicule",
            (
                Field("immatriculation", "Immatriculation"),
                Field("vin", "VIN"),
                Field("achat_date", "Date d'achat", "date"),
                Field("achat_km", "Kilométrage à l'achat", "int"),
                Field("pneus", "Pneus (dimension, marque, pression)", "textarea"),
                Field("refs_utiles", "Références utiles (filtres, huile, ampoules…)", "textarea"),
                Field("notes", "Notes", "textarea"),
            ),
        ),
    )
}
SQL_TYPE = {"int": "INTEGER", "real": "REAL", "contact": "INTEGER", "bool": "INTEGER", "facture": "INTEGER"}
DEADLINE_NAMES = (  # suggestions only: the intervals come from the vehicle's own manual
    "Vidange moteur",
    "Filtre à air",
    "Filtre à gazole",
    "Filtre d'habitacle",
    "Courroie de distribution",
    "Courroie d'accessoires",
    "Liquide de frein",
    "Liquide de refroidissement",
    "Huile de boîte / ponts",
    "Contrôle technique",
    "Assurance",
)
SOON_DAYS, SOON_KM = 30, 1000


class Invalid(ValueError):
    """A form value that cannot be stored (message in French, shown above the form)."""


def db_path(root: Path) -> Path:
    return root / FOLDER / DB_NAME


def _schema() -> str:
    tables = []
    for kind in KINDS.values():
        cols = [f"{f.name} {SQL_TYPE.get(f.type, 'TEXT')}" for f in kind.fields]
        if kind.name == "fiche":
            tables.append(
                f"CREATE TABLE IF NOT EXISTS fiche (vehicule TEXT PRIMARY KEY, {', '.join(cols)}, modifie_le TEXT)"
            )
            continue
        head = "id INTEGER PRIMARY KEY" + (", vehicule TEXT NOT NULL" if kind.per_vehicle else "")
        tables.append(
            f"CREATE TABLE IF NOT EXISTS {kind.name} ({head}, {', '.join(cols)}, cree_le TEXT, modifie_le TEXT)"
        )
    tables.append(
        "CREATE TABLE IF NOT EXISTS entretien_ligne (id INTEGER PRIMARY KEY, entretien_id INTEGER NOT NULL,"
        " ref TEXT, libelle TEXT, quantite REAL, prix REAL)"
    )
    tables.append(factures.SCHEMA)
    tables.append("CREATE TABLE IF NOT EXISTS meta (cle TEXT PRIMARY KEY, valeur TEXT)")
    return ";\n".join(tables) + ";"


@contextmanager
def connect(root: Path):
    """The carnet of this data folder, created (and filled from the existing files) on first use."""
    path = db_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=DELETE")
        con.executescript(_schema())
        upgrade(con)
        if con.execute("SELECT 1 FROM meta WHERE cle = 'import'").fetchone() is None:
            import_existing(con, root)
        yield con
        con.commit()
    finally:
        con.close()


def upgrade(con: sqlite3.Connection) -> None:
    """Bring a carnet made by an older version up to date: missing columns, parts text -> lines."""
    for kind in KINDS.values():
        have = {r["name"] for r in con.execute(f"PRAGMA table_info({kind.name})")}
        for f in kind.fields:
            if f.name not in have:
                con.execute(f"ALTER TABLE {kind.name} ADD COLUMN {f.name} {SQL_TYPE.get(f.type, 'TEXT')}")
    have = {r["name"] for r in con.execute("PRAGMA table_info(entretien)")}
    if "pieces" in have:  # 0.2.0: one free text per maintenance, « réf. — libellé — qté — prix » per line
        for row in con.execute("SELECT id, pieces FROM entretien WHERE pieces IS NOT NULL AND pieces != ''").fetchall():
            save_lines(con, row["id"], [_split_line(line) for line in row["pieces"].splitlines() if line.strip()])
        con.execute("UPDATE entretien SET pieces = NULL")


def _split_line(text: str) -> dict:
    parts = [p.strip() for p in re.split(r"\s+[—–-]\s+", text.strip())] + [""] * 4
    return {"ref": parts[0], "libelle": parts[1], "quantite": parts[2], "prix": parts[3]}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- values from forms


def clean(kind: Kind, form: dict[str, str]) -> dict:
    """Form strings -> stored values; raises Invalid with a message for the person."""
    values: dict = {}
    for f in kind.fields:
        raw = (form.get(f.name) or "").strip()
        if f.type == "bool":
            values[f.name] = 1 if raw else 0
            continue
        if not raw:
            if f.required:
                raise Invalid(f"« {f.label} » est obligatoire.")
            values[f.name] = None
            continue
        try:
            if f.type in ("int", "contact", "facture"):
                values[f.name] = int(raw.replace(" ", "").replace(" ", ""))
            elif f.type == "real":
                values[f.name] = float(raw.replace(" ", "").replace("€", "").replace(",", "."))
            elif f.type == "date":
                values[f.name] = date.fromisoformat(raw).isoformat()
            else:
                values[f.name] = raw
        except ValueError:
            raise Invalid(f"« {f.label} » : valeur incorrecte ({raw}).") from None
        if f.type == "select" and raw not in f.choices:
            raise Invalid(f"« {f.label} » : choix inconnu ({raw}).")
    if kind.name == "echeance" and not (values["tous_les_km"] or values["tous_les_mois"]):
        raise Invalid("Indiquer un intervalle : tous les … km, tous les … mois, ou les deux.")
    return values


# ---------------------------------------------------------------- reading and writing


def records(con: sqlite3.Connection, kind: Kind, vehicule: str | None = None) -> list[dict]:
    sql = f"SELECT * FROM {kind.name}"
    params: list = []
    if kind.per_vehicle:
        sql += " WHERE vehicule = ?"
        params.append(vehicule)
    return [dict(r) for r in con.execute(f"{sql} ORDER BY {kind.order}", params)]


def get(con: sqlite3.Connection, kind: Kind, record_id: int) -> dict | None:
    row = con.execute(f"SELECT * FROM {kind.name} WHERE id = ?", [record_id]).fetchone()
    return dict(row) if row else None


def save(
    con: sqlite3.Connection, kind: Kind, values: dict, record_id: int | None = None, vehicule: str | None = None
) -> int:
    cols = [f.name for f in kind.fields]
    if record_id is None:
        extra = ["vehicule"] if kind.per_vehicle else []
        names = [*extra, *cols, "cree_le", "modifie_le"]
        params = [*([vehicule] if kind.per_vehicle else []), *(values.get(c) for c in cols), now(), now()]
        cur = con.execute(
            f"INSERT INTO {kind.name} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", params
        )
        return cur.lastrowid
    sets = ", ".join(f"{c} = ?" for c in [*cols, "modifie_le"])
    con.execute(f"UPDATE {kind.name} SET {sets} WHERE id = ?", [*(values.get(c) for c in cols), now(), record_id])
    return record_id


def delete(con: sqlite3.Connection, kind: Kind, record_id: int) -> None:
    con.execute(f"DELETE FROM {kind.name} WHERE id = ?", [record_id])
    if kind.name == "entretien":
        con.execute("DELETE FROM entretien_ligne WHERE entretien_id = ?", [record_id])
    if kind.name == "contact":
        con.execute("UPDATE entretien SET contact_id = NULL WHERE contact_id = ?", [record_id])


def sheet(con: sqlite3.Connection, vehicule: str) -> dict:
    row = con.execute("SELECT * FROM fiche WHERE vehicule = ?", [vehicule]).fetchone()
    return dict(row) if row else {}


def save_sheet(con: sqlite3.Connection, vehicule: str, values: dict) -> None:
    cols = [f.name for f in KINDS["fiche"].fields]
    con.execute(
        f"INSERT INTO fiche (vehicule, {', '.join(cols)}, modifie_le) VALUES (?, {', '.join('?' * len(cols))}, ?)"
        f" ON CONFLICT(vehicule) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in cols)},"
        " modifie_le = excluded.modifie_le",
        [vehicule, *(values.get(c) for c in cols), now()],
    )


def contacts_by_id(con: sqlite3.Connection) -> dict[int, dict]:
    rows = con.execute("SELECT id, nom, categorie, email, web FROM contact ORDER BY nom COLLATE NOCASE")
    return {r["id"]: dict(r) for r in rows}


def search_contacts(con: sqlite3.Connection, q: str = "", categorie: str = "") -> list[dict]:
    sql, params = "SELECT * FROM contact WHERE 1", []
    if categorie:
        sql += " AND categorie = ?"
        params.append(categorie)
    if q:
        like = f"%{q}%"
        sql += " AND (nom LIKE ? OR activite LIKE ? OR adresse LIKE ? OR notes LIKE ? OR vehicules LIKE ?)"
        params += [like] * 5
    return [dict(r) for r in con.execute(f"{sql} ORDER BY {KINDS['contact'].order}", params)]


def notes(con: sqlite3.Connection, vehicule: str | None = None, done: bool = False) -> list[dict]:
    """Reminders still to do (or done), for one vehicle (with the general ones) or all."""
    sql, params = "SELECT * FROM note WHERE fait = ?", [1 if done else 0]
    if vehicule is not None:
        sql += " AND (vehicule = ? OR vehicule IS NULL)"
        params.append(vehicule)
    return [dict(r) for r in con.execute(f"{sql} ORDER BY {KINDS['note'].order}", params)]


def toggle_note(con: sqlite3.Connection, record_id: int) -> None:
    con.execute("UPDATE note SET fait = 1 - COALESCE(fait, 0), modifie_le = ? WHERE id = ?", [now(), record_id])


def lines(con: sqlite3.Connection, entretien_id: int) -> list[dict]:
    return [
        dict(r) for r in con.execute("SELECT * FROM entretien_ligne WHERE entretien_id = ? ORDER BY id", [entretien_id])
    ]


def lines_by_entretien(con: sqlite3.Connection, vehicule: str) -> dict[int, list[dict]]:
    found: dict[int, list[dict]] = {}
    rows = con.execute(
        "SELECT l.* FROM entretien_ligne l JOIN entretien e ON e.id = l.entretien_id"
        " WHERE e.vehicule = ? ORDER BY l.id",
        [vehicule],
    )
    for r in rows:
        found.setdefault(r["entretien_id"], []).append(dict(r))
    return found


def clean_lines(form_lines: list[dict]) -> list[dict]:
    """Rows of the parts table of the form; empty rows are dropped, numbers checked."""
    rows = []
    for n, raw in enumerate(form_lines, 1):
        row = {k: (raw.get(k) or "").strip() for k in ("ref", "libelle", "quantite", "prix")}
        if not any(row.values()):
            continue
        for k, label in (("quantite", "quantité"), ("prix", "prix")):
            try:
                row[k] = float(row[k].replace(" ", "").replace("€", "").replace(",", ".")) if row[k] else None
            except ValueError:
                raise Invalid(f"Pièce {n} : {label} incorrect ({row[k]}).") from None
        rows.append(row)
    return rows


def save_lines(con: sqlite3.Connection, entretien_id: int, rows: list[dict]) -> None:
    con.execute("DELETE FROM entretien_ligne WHERE entretien_id = ?", [entretien_id])
    for row in rows:
        values = {**row}
        for k in ("quantite", "prix"):
            if isinstance(values.get(k), str):
                values[k] = _number(values[k])
        con.execute(
            "INSERT INTO entretien_ligne (entretien_id, ref, libelle, quantite, prix) VALUES (?, ?, ?, ?, ?)",
            [
                entretien_id,
                values.get("ref") or None,
                values.get("libelle") or None,
                values.get("quantite"),
                values.get("prix"),
            ],
        )


def mark_done(con: sqlite3.Connection, rule_ids: list[int], vehicule: str, when: str, km: int | None) -> None:
    """A maintenance covers these deadlines: their last time becomes this one (never moved back in time)."""
    for rule_id in rule_ids:
        con.execute(
            "UPDATE echeance SET derniere_date = ?, dernier_km = COALESCE(?, dernier_km), modifie_le = ?"
            " WHERE id = ? AND vehicule = ? AND (derniere_date IS NULL OR derniere_date <= ?)",
            [when, km, now(), rule_id, vehicule, when],
        )


def add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    last = [31, 29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return date(year, month, min(day.day, last[month - 1]))


def deadline_state(rule: dict, km_now: int | None, today: date | None = None) -> dict:
    """When a deadline comes next (date and/or km) and its state: dépassée, bientôt, ok, inconnue."""
    today = today or date.today()
    last_date = date.fromisoformat(rule["derniere_date"]) if rule.get("derniere_date") else None
    next_date = add_months(last_date, rule["tous_les_mois"]) if last_date and rule.get("tous_les_mois") else None
    next_km = (
        rule["dernier_km"] + rule["tous_les_km"]
        if rule.get("dernier_km") is not None and rule.get("tous_les_km")
        else None
    )
    days_left = (next_date - today).days if next_date else None
    km_left = next_km - km_now if next_km is not None and km_now is not None else None
    if days_left is None and km_left is None:
        state = "inconnue"
    elif (days_left is not None and days_left < 0) or (km_left is not None and km_left < 0):
        state = "dépassée"
    elif (days_left is not None and days_left <= SOON_DAYS) or (km_left is not None and km_left <= SOON_KM):
        state = "bientôt"
    else:
        state = "ok"
    return {
        "prochaine_date": next_date.isoformat() if next_date else None,
        "prochain_km": next_km,
        "jours": days_left,
        "km_restants": km_left,
        "etat": state,
    }


STATE_ORDER = {"dépassée": 0, "bientôt": 1, "inconnue": 2, "ok": 3}


def deadlines(con: sqlite3.Connection, vehicule: str | None = None, today: date | None = None) -> list[dict]:
    """The deadlines of a vehicle (or of all), most urgent first."""
    sql, params = "SELECT * FROM echeance", []
    if vehicule is not None:
        sql += " WHERE vehicule = ?"
        params.append(vehicule)
    km_cache: dict[str, int | None] = {}
    found = []
    for r in con.execute(f"{sql} ORDER BY nom COLLATE NOCASE", params).fetchall():
        rule = dict(r)
        if rule["vehicule"] not in km_cache:
            known = last_km(con, rule["vehicule"])
            km_cache[rule["vehicule"]] = known["km"] if known else None
        found.append({**rule, **deadline_state(rule, km_cache[rule["vehicule"]], today)})
    return sorted(found, key=lambda d: (STATE_ORDER[d["etat"]], d["jours"] if d["jours"] is not None else 10**6))


def costs(con: sqlite3.Connection, vehicule: str) -> list[dict]:
    """Money spent per year: maintenance by a garage, by me, and equipment fitted; the total."""
    years: dict[str, dict] = {}
    for r in con.execute(
        "SELECT substr(e.date, 1, 4) AS an, e.par, SUM(COALESCE(e.cout, (SELECT SUM(COALESCE(l.prix, 0) *"
        " COALESCE(l.quantite, 1)) FROM entretien_ligne l WHERE l.entretien_id = e.id), 0)) AS total"
        " FROM entretien e WHERE e.vehicule = ? GROUP BY an, e.par",
        [vehicule],
    ):
        years.setdefault(r["an"], {"an": r["an"], "garage": 0.0, "moi": 0.0, "materiel": 0.0})[r["par"]] += (
            r["total"] or 0
        )
    for r in con.execute(
        "SELECT substr(COALESCE(modifie_le, cree_le), 1, 4) AS an, SUM(prix) AS total FROM materiel"
        " WHERE vehicule = ? AND statut = 'posé' AND prix IS NOT NULL GROUP BY an",
        [vehicule],
    ):
        years.setdefault(r["an"], {"an": r["an"], "garage": 0.0, "moi": 0.0, "materiel": 0.0})["materiel"] += r["total"]
    rows = sorted(years.values(), key=lambda y: y["an"], reverse=True)
    for y in rows:
        y["total"] = y["garage"] + y["moi"] + y["materiel"]
    return rows


def last_km(con: sqlite3.Connection, vehicule: str) -> dict | None:
    """The highest mileage known for the vehicle, from maintenance and readings."""
    row = con.execute(
        "SELECT km, date FROM (SELECT km, date FROM entretien WHERE vehicule = ? AND km IS NOT NULL"
        " UNION ALL SELECT km, date FROM releve WHERE vehicule = ?) ORDER BY km DESC LIMIT 1",
        [vehicule, vehicule],
    ).fetchone()
    return dict(row) if row else None


def summary(con: sqlite3.Connection, vehicule: str) -> dict:
    count = lambda sql: con.execute(sql, [vehicule]).fetchone()[0]  # noqa: E731
    return {
        "entretiens": count("SELECT COUNT(*) FROM entretien WHERE vehicule = ?"),
        "a_trouver": count("SELECT COUNT(*) FROM piece WHERE vehicule = ? AND statut = 'à trouver'"),
        "notes": count("SELECT COUNT(*) FROM note WHERE vehicule = ? AND fait = 0"),
        "alertes": sum(d["etat"] in ("dépassée", "bientôt") for d in deadlines(con, vehicule)),
        "km": last_km(con, vehicule),
    }


# ---------------------------------------------------------------- import of what existed before the carnet

EXAMPLE = re.compile(r"exemple", re.I)


def _joined(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, list):
        return "; ".join(str(v) for v in value) or None
    return str(value).strip() or None


def _notes(*parts: str | None) -> str | None:
    return "\n".join(p for p in parts if p) or None


def _insert(con: sqlite3.Connection, kind: str, owner: str | None, /, **values) -> int:
    """One imported record; `owner` is the vehicle of a per-vehicle kind (positional: `vehicule` may be a field)."""
    k = KINDS[kind]
    return save(con, k, {f.name: values.get(f.name) for f in k.fields}, vehicule=owner)


def _rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return [r for r in csv.DictReader(fh) if not EXAMPLE.search(" ".join(v or "" for v in r.values()))]


def _number(value: str | None, kind=float):
    try:
        return kind(str(value).replace(" ", "").replace(",", ".")) if value not in (None, "") else None
    except ValueError:
        return None


def _iso(value: str | None) -> str | None:
    try:
        return date.fromisoformat((value or "").strip()).isoformat()
    except ValueError:
        return None


def _identity(path: Path) -> dict:
    """VIN and registration from the Markdown identity table (`| VIN | … |`)."""
    found = {}
    if not path.is_file():
        return found
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        cells = [re.sub(r"[*`]", "", c).strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or cells[1] in ("", "…"):
            continue
        name, value = cells[0].lower(), cells[1]
        if name == "vin":
            vin = re.search(r"\b[A-HJ-NPR-Z0-9]{17}\b", value)
            found["vin"] = vin.group(0) if vin else value
            if vin and value != vin.group(0):  # a comment follows the number: keep it in the notes
                found["notes"] = f"VIN : {value}"
        elif name.startswith("immatriculation"):
            found["immatriculation"] = value
    return found


def import_existing(con: sqlite3.Connection, root: Path) -> dict[str, int]:
    """Fill a new carnet from `_carnet/carnet-initial.toml` and each `<vehicle>/_vehicule/`; example rows are skipped.

    The source files stay where they are.
    """
    done = {"contact": 0, "materiel": 0, "piece": 0, "note": 0, "entretien": 0, "releve": 0, "fiche": 0}
    seed = root / FOLDER / SEED
    if seed.is_file():
        data = tomllib.loads(seed.read_text(encoding="utf-8"))
        for c in data.get("contact", []):
            if c.get("categorie") not in CONTACT_CATEGORIES:
                c["categorie"] = "contact"
            extra = [
                f"SIREN {c['siren']}" if c.get("siren") else None,
                f"Horaires : {c['horaires']}" if c.get("horaires") else None,
            ]
            _insert(
                con,
                "contact",
                None,
                **{**c, "notes": _notes(c.get("notes"), *extra), "a_verifier": _joined(c.get("a_verifier"))},
            )
            done["contact"] += 1
        for m in data.get("materiel", []):
            statut = m.get("statut") if m.get("statut") in GEAR_STATUS else "envisagé"
            verify = _joined(m.get("a_verifier"))
            _insert(
                con,
                "materiel",
                m.get("vehicule"),
                **{
                    **m,
                    "statut": statut,
                    "notes": _notes(
                        (m.get("notes") or "").strip() or None, f"À vérifier : {verify}" if verify else None
                    ),
                },
            )
            done["materiel"] += 1
        for n in data.get("a_faire", []):
            priority = n.get("priorite") if n.get("priorite") in PRIORITIES else "normale"
            _insert(
                con,
                "note",
                None,
                texte=n.get("texte"),
                vehicule=n.get("vehicule"),
                priorite=priority,
                notes=(n.get("notes") or "").strip() or None,
                fait=0,
            )
            done["note"] += 1
        for p in data.get("piece_a_trouver", []):
            _insert(
                con,
                "piece",
                p.get("vehicule"),
                libelle=p.get("piece"),
                statut="à trouver",
                docs=_joined(p.get("docs")),
                notes=p.get("notes"),
            )
            done["piece"] += 1
    for vdir in sorted(d for d in root.iterdir() if d.is_dir() and not d.name.startswith((".", "_"))):
        v, own = vdir.name, vdir / VEHICLE_FOLDER
        if not own.is_dir():
            continue
        for r in _rows(own / "04_References_montees.csv"):
            if not (r.get("piece") or "").strip():
                continue
            posed = _iso(r.get("date_pose"))
            _insert(
                con,
                "piece",
                v,
                libelle=r.get("piece"),
                statut="posée" if posed else "référence",
                systeme=r.get("systeme"),
                ref=r.get("ref_toyota") or r.get("ref_oem"),
                ref_equivalent=r.get("ref_equivalent"),
                marque=r.get("marque"),
                fournisseur=r.get("fournisseur"),
                date_pose=posed,
                km_pose=_number(r.get("km_pose"), int),
                docs=_notes(r.get("source_1"), r.get("source_2")),
                notes=r.get("notes"),
            )
            done["piece"] += 1
        for r in _rows(own / "02_Historique_entretien.csv"):
            if not _iso(r.get("date")) or not (r.get("operation") or "").strip():
                continue
            atelier = (r.get("atelier") or "").strip()
            mine = atelier.lower().replace("ê", "e").startswith("soi") or atelier.lower() == "moi"
            entretien_id = _insert(
                con,
                "entretien",
                v,
                date=_iso(r.get("date")),
                km=_number(r.get("km"), int),
                par="moi" if mine or not atelier else "garage",
                operations=r.get("operation"),
                cout=_number(r.get("cout_eur")),
                notes=_notes(
                    None if mine else atelier,
                    f"Source : {r['source_doc']}" if r.get("source_doc") else None,
                    r.get("notes"),
                ),
            )
            if (r.get("pieces_refs") or "").strip():
                save_lines(con, entretien_id, [{"ref": r["pieces_refs"].strip(), "quantite": r.get("quantite")}])
            done["entretien"] += 1
        for r in _rows(own / "05_Suivi_consommation.csv"):
            km = _number(r.get("km"), int)
            if _iso(r.get("date")) and km:
                _insert(con, "releve", v, date=_iso(r.get("date")), km=km, notes="plein")
                done["releve"] += 1
        identity = _identity(own / "01_Identite_vehicule.md")
        if identity:
            save_sheet(con, v, identity)
            done["fiche"] += 1
    con.execute("INSERT OR REPLACE INTO meta VALUES ('import', ?)", [f"{now()} {done}"])
    return done
