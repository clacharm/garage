"""Invoices and quotes of a vehicle: the files in `<vehicle>/_vehicule/Factures/` (and `Devis_Factures/`), their text
(see `ocr`) kept in the carnet, and what can be read from it to prefill a maintenance.

Reading an invoice only proposes values: the person checks and corrects them in the maintenance form.
"""

import re
import sqlite3
import unicodedata
from datetime import date, datetime
from pathlib import Path

from garage import ocr

FOLDERS = ("_vehicule/Factures", "_vehicule/Devis_Factures")
UPLOAD_FOLDER = "_vehicule/Factures"
MAX_UPLOAD = 40 * 1024 * 1024

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS facture (id INTEGER PRIMARY KEY, vehicule TEXT NOT NULL, chemin TEXT NOT NULL,"
    " methode TEXT, texte TEXT, lu_le TEXT, entretien_id INTEGER, UNIQUE (vehicule, chemin))"
)

AMOUNT = r"\d{1,3}(?:[   ]\d{3})+(?:[,.]\d{2})|\d+[,.]\d{2}"
QTY = r"\d+(?:[,.]\d+)?"
LINE = re.compile(rf"^\s*(?P<lib>\S.*?)\s{{2,}}(?P<qte>{QTY})\s+(?P<amounts>(?:(?:{AMOUNT})\s*){{1,3}})$")
TOTAL = re.compile(r"total\s*t\.?\s*t\.?\s*c|net\s*[àa]\s*payer|montant\s*t\.?\s*t\.?\s*c|total\s*[àa]\s*payer", re.I)
NOT_A_PART = re.compile(  # totals and the VAT summary (« Exo 448,00 Pièces », « Base HT »…)
    r"total|t\.?v\.?a|net\s*[àa]\s*payer|acompte|remise\s+globale|sous[- ]total|^exo\b|base\s*h\.?t|r[ée]capitulatif",
    re.I,
)
REF = re.compile(r"^(?=.*\d)[A-Z0-9][A-Z0-9./-]{4,}$")
DATE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})\b")
MONTHS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
DATE_WORDS = re.compile(rf"\b(\d{{1,2}})(?:er)?\s+({'|'.join(MONTHS)})\s+(\d{{4}})\b", re.I)
KM = re.compile(  # on one line: « Km : 123 456 » or « 123 456 km »
    r"\b(?:km|kilom[ée]trage)\b[ \t]*[:.]?[ \t]*(\d[\d   .]{2,8}\d)\b|\b(\d[\d   .]{2,8}\d)[ \t]*km\b", re.I
)
VIN = re.compile(r"\b(?=[A-HJ-NPR-Z0-9]*\d)(?=[A-HJ-NPR-Z0-9]*[A-Z])[A-HJ-NPR-Z0-9]{17}\b")
PLATE = re.compile(r"\b([A-Z]{2})\s*-?\s*(\d{3})\s*-?\s*([A-Z]{2})\b")
PHONE = re.compile(r"\bt[ée]l(?:[ée]phone)?\.?\s*:?\s*((?:\+33\s?|0)[1-9](?:[ .-]?\d{2}){4})", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ADDRESS = re.compile(
    r"^\d|^(?:z\.?[ia]\.?c?|rue|avenue|av\.|route|chemin|bd|boulevard|place|impasse|all[ée]e|lieu[- ]dit|quai)\b", re.I
)
WEB = re.compile(r"((?:https?:[/\\]{2})?www\.[\w-]+(?:\.[\w-]+)+)", re.I)


def amount(text: str | None) -> float | None:
    if not text:
        return None
    try:
        return float(re.sub(r"[   ]", "", text).replace(",", "."))
    except ValueError:
        return None


def _first_column(line: str) -> str:
    return re.split(r"\s{2,}", line.strip())[0] if line.strip() else ""


def _date(text: str) -> str | None:
    for m in DATE.finditer(text):
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        year += 2000 if year < 100 else 0
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            continue
    m = DATE_WORDS.search(text)
    if m:
        return date(int(m.group(3)), MONTHS.index(m.group(2).lower()) + 1, int(m.group(1))).isoformat()
    return None


def _lines(text: str) -> list[dict]:
    found = []
    for raw in text.splitlines():
        m = LINE.match(raw.rstrip())
        if not m or NOT_A_PART.search(m.group("lib")):
            continue
        qty = amount(m.group("qte")) or 0
        amounts = [amount(a) for a in re.findall(AMOUNT, m.group("amounts"))]
        if qty <= 0 or not amounts:
            continue
        label = m.group("lib").strip()
        ref, _, rest = label.partition(" ")
        if not (REF.match(ref) and rest):
            ref, rest = "", label
        total = amounts[-1]  # the last column: the amount paid for the line (incl. VAT when there are several)
        found.append({"ref": ref, "libelle": rest.strip(), "quantite": qty, "prix": round(total / qty, 2)})
    return found


def parse(text: str) -> dict:
    """What can be read from an invoice: type, date, total, mileage, VIN, plate, garage and its details, lines."""
    head = text[:2000]
    lower = head.lower()
    devis, facture = lower.find("devis"), lower.find("facture")
    kind = "devis" if devis >= 0 and (facture < 0 or devis < facture) else "facture"
    total = None
    for line in text.splitlines():
        if TOTAL.search(line):
            amounts = re.findall(AMOUNT, line)
            if amounts:
                total = amount(amounts[-1])
    km = None
    for m in KM.finditer(text):
        value = int(re.sub(r"\D", "", m.group(1) or m.group(2)))
        if 100 <= value <= 2_000_000:
            km = value
            break
    lines = [ln for ln in text.splitlines() if ln.strip()]
    name = _first_column(lines[0]) if lines else ""
    start = 1
    if ADDRESS.match(name):  # the name was missed (a logo): the header starts with the address
        name, start = "", 0
    address = []
    for line in lines[start : start + 5]:
        first = _first_column(line)
        if PHONE.search(line) or EMAIL.search(line) or re.match(r"(t[ée]l|fax|e-?mail|site)", first, re.I):
            break
        address.append(first)
    plate = PLATE.search(text)
    vin = VIN.search(text)
    phone, email, web = PHONE.search(head), EMAIL.search(head), WEB.search(head)
    if not name and (email or web):  # « contact@onlyland.fr » -> « Onlyland »
        name = domain(email.group(0) if email else web.group(1)).split(".")[0].capitalize()
    return {
        "type": kind,
        "date": _date(text),
        "total": total,
        "km": km,
        "vin": vin.group(0) if vin else None,
        "immatriculation": "-".join(plate.groups()) if plate else None,
        "garage": {
            "nom": name,
            "adresse": "\n".join(a for a in address if a) or None,
            "telephone": phone.group(1) if phone else None,
            "email": email.group(0) if email else None,
            "web": web.group(1).replace("\\", "/") if web else None,
        },
        "lignes": _lines(text),
    }


def _key(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", plain)


def domain(address: str | None) -> str:
    """« contact@onlyland.fr », « http://www.onlyland.fr/x » -> « onlyland.fr »."""
    if not address:
        return ""
    host = address.split("@")[-1].replace("\\", "/").split("//")[-1].split("/")[0].lower()
    return host.removeprefix("www.")


def match_contact(garage: dict, contacts: dict[int, dict]) -> int | None:
    """The address card of the garage read on an invoice: same e-mail or web domain, or a name inside the other."""
    domains = {d for d in (domain(garage.get("email")), domain(garage.get("web"))) if d}
    for cid, c in contacts.items():
        if domains & {d for d in (domain(c.get("email")), domain(c.get("web"))) if d}:
            return cid
    key = _key(garage.get("nom") or "")
    if len(key) < 4:
        return None
    for cid, c in contacts.items():
        other = _key(c["nom"])
        if len(other) >= 4 and (other in key or key in other):
            return cid
    return None


# ---------------------------------------------------------------- files and records


def files(vroot: Path) -> list[str]:
    """Readable invoice and quote files of the vehicle, newest first."""
    found = []
    for folder in FOLDERS:
        base = vroot / folder
        if base.is_dir():
            found += [
                p
                for p in base.rglob("*")
                if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in ocr.READABLE
            ]
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [p.relative_to(vroot).as_posix() for p in found]


def safe_name(filename: str) -> str:
    """A file name without folders nor odd characters; the extension is kept."""
    base = Path(filename.replace("\\", "/")).name
    stem, suffix = Path(base).stem, Path(base).suffix.lower()
    stem = re.sub(r"[^\w .()'-]+", "_", stem).strip(" ._") or "facture"
    return f"{stem[:80]}{suffix}"


def store(vroot: Path, filename: str, data: bytes) -> str:
    """Save an uploaded file in `_vehicule/Factures/`, never over an existing one; its path in the vehicle folder."""
    name = safe_name(filename)
    if Path(name).suffix not in ocr.READABLE:
        raise ocr.Unreadable("Format non accepté : PDF, JPEG ou PNG. Une photo HEIC : l'exporter en JPEG.")
    if len(data) > MAX_UPLOAD:
        raise ocr.Unreadable("Fichier trop gros (40 Mo au plus).")
    folder = vroot / UPLOAD_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    target, n = folder / name, 1
    while target.exists():
        n += 1
        target = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
    target.write_bytes(data)
    return target.relative_to(vroot).as_posix()


def records(con: sqlite3.Connection, vehicule: str) -> dict[str, dict]:
    con.execute(SCHEMA)
    return {r["chemin"]: dict(r) for r in con.execute("SELECT * FROM facture WHERE vehicule = ?", [vehicule])}


def get(con: sqlite3.Connection, facture_id: int) -> dict | None:
    con.execute(SCHEMA)
    row = con.execute("SELECT * FROM facture WHERE id = ?", [facture_id]).fetchone()
    return dict(row) if row else None


def save_text(con: sqlite3.Connection, vehicule: str, chemin: str, texte: str, methode: str) -> int:
    con.execute(SCHEMA)
    con.execute(
        "INSERT INTO facture (vehicule, chemin, methode, texte, lu_le) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (vehicule, chemin) DO UPDATE SET methode = excluded.methode, texte = excluded.texte,"
        " lu_le = excluded.lu_le",
        [vehicule, chemin, methode, texte, datetime.now().isoformat(timespec="seconds")],
    )
    return con.execute("SELECT id FROM facture WHERE vehicule = ? AND chemin = ?", [vehicule, chemin]).fetchone()[0]


def link(con: sqlite3.Connection, facture_id: int, entretien_id: int) -> None:
    con.execute(SCHEMA)
    con.execute("UPDATE facture SET entretien_id = ? WHERE id = ?", [entretien_id, facture_id])


def maintenance_defaults(facture: dict, contacts: dict[int, dict]) -> tuple[dict, list[dict]]:
    """Values and part lines to prefill a maintenance from a read invoice."""
    found = parse(facture.get("texte") or "")
    contact_id = match_contact(found["garage"], contacts)
    name = Path(facture["chemin"]).name
    labels = [ln["libelle"] for ln in found["lignes"] if ln["libelle"]]
    values = {
        "vehicule": facture["vehicule"],
        "date": found["date"] or date.today().isoformat(),
        "km": found["km"],
        "par": "garage" if found["garage"]["nom"] else "moi",
        "contact_id": contact_id,
        "operations": "\n".join(labels) or f"Voir {found['type']} {name}",
        "cout": found["total"],
        "notes": f"D'après {'le devis' if found['type'] == 'devis' else 'la facture'} {name}"
        + ("" if contact_id or not found["garage"]["nom"] else f" — {found['garage']['nom']}"),
        "facture_id": facture["id"],
    }
    return values, found["lignes"]
