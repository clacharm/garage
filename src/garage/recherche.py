"""Search in the carnet (maintenance, parts, equipment, reminders, addresses), in the text of the invoices read and in
the records of the log books (journal de bord, Markdown files of each vehicle).

The carnet is small: rows are read and matched in Python, every word of the query must appear, without accents nor
capitals (« vidange » finds « VIDANGE », « echappement » finds « échappement »). The manuals keep their own full-text
index (`vehicles`), see `manual_query` for a query typed by anyone.
"""

import re
import sqlite3
import unicodedata
from pathlib import Path

from garage import carnet, factures, vehicles, workshop

SNIPPET = 160  # characters of invoice text shown around the first word found
LIMIT = 50  # results per group


def plain(text: str | None) -> str:
    """Lower case, without accents: what the words are compared on."""
    decomposed = unicodedata.normalize("NFD", text or "")  # NFD, not NFKD: « … » must stay one character
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def words(query: str) -> list[str]:
    return [w for w in re.split(r"\s+", plain(query).replace('"', " ")) if w]


def matches(terms: list[str], *fields) -> bool:
    haystack = plain(" ".join(str(f) for f in fields if f not in (None, "")))
    return bool(terms) and all(t in haystack for t in terms)


def snippet(text: str, terms: list[str]) -> str:
    """The piece of `text` around the first word found (same length in the plain and the original text)."""
    flat = re.sub(r"\s+", " ", text or "")
    low = plain(flat)
    if len(low) != len(flat):  # a character that does not decompose into one: give the start
        return flat[:SNIPPET]
    at = min((low.find(t) for t in terms if low.find(t) >= 0), default=0)
    start = max(0, at - SNIPPET // 3)
    piece = flat[start : start + SNIPPET]
    return ("…" if start else "") + piece + ("…" if start + SNIPPET < len(flat) else "")


GROUPS = (  # kind, fields searched
    ("entretien", ("operations", "notes", "date")),
    ("piece", ("libelle", "systeme", "ref", "ref_equivalent", "marque", "fournisseur", "docs", "notes", "statut")),
    ("materiel", ("nom", "marque", "fournisseur", "notes", "statut")),
    ("echeance", ("nom", "notes")),
    ("note", ("texte", "notes")),
    ("contact", ("nom", "categorie", "activite", "adresse", "telephone", "email", "web", "vehicules", "notes")),
)


def search(
    con: sqlite3.Connection, query: str, vehicule: str | None = None, root: Path | None = None
) -> dict[str, list[dict]]:
    """Results by group (only the groups that found something); `vehicule` keeps that vehicle (and general rows).

    With `root` (the data folder), an invoice whose file is gone is left out."""
    terms = words(query)
    if not terms:
        return {}
    lines: dict[int, str] = {}
    for r in con.execute("SELECT entretien_id, ref, libelle FROM entretien_ligne"):
        lines[r["entretien_id"]] = lines.get(r["entretien_id"], "") + f" {r['ref'] or ''} {r['libelle'] or ''}"
    found: dict[str, list[dict]] = {}
    for name, cols in GROUPS:
        kind = carnet.KINDS[name]
        rows = []
        for row in con.execute(f"SELECT * FROM {name} ORDER BY {kind.order}"):
            row = dict(row)
            owner = row.get("vehicule")
            if vehicule is not None and owner not in (None, vehicule):
                continue
            extra = lines.get(row["id"], "") if name == "entretien" else ""
            if matches(terms, *(row.get(c) for c in cols), extra):
                rows.append(row)
        if rows:
            found[name] = rows[:LIMIT]
    con.execute(factures.SCHEMA)
    invoices = []
    for row in con.execute("SELECT * FROM facture ORDER BY lu_le DESC"):
        row = dict(row)
        if vehicule is not None and row["vehicule"] != vehicule:
            continue
        if root is not None and not (root / row["vehicule"] / row["chemin"]).is_file():
            continue
        if matches(terms, row["texte"], row["chemin"]):
            invoices.append(
                {**row, "extrait": snippet(row["texte"] or "", terms), "nom": row["chemin"].rsplit("/", 1)[-1]}
            )
    if invoices:
        found["facture"] = invoices[:LIMIT]
    if root is not None and (records := journal(root, query, vehicule)):
        found["journal"] = records
    return found


def journal(root: Path, query: str, vehicule: str | None = None) -> list[dict]:
    """The log-book records (title, type, date, text) holding every word, newest first; `vehicule` keeps that one."""
    terms = words(query)
    if not terms:
        return []
    names = [v for v in vehicles.vehicles(root) if not vehicles.is_shared(v) and vehicule in (None, v)]
    found = [
        {
            "vehicule": v,
            "slug": e.slug,
            "titre": e.titre,
            "type": e.type,
            "date": e.date,
            "statut": e.statut,
            "extrait": snippet(e.texte, terms),
        }
        for v in names
        for e in workshop.entries(root / v)
        if matches(terms, e.titre, e.type, e.date, e.texte)
    ]
    return sorted(found, key=lambda r: r["date"], reverse=True)[:LIMIT]


def manual_query(query: str) -> str:
    """A full-text (FTS5) query from words typed by anyone: each word quoted, so « 1HD-FTE » or « O'ring » never
    break the syntax; the last word also matches as a prefix."""
    parts = [w.replace('"', "") for w in re.split(r"\s+", query.strip()) if w.replace('"', "")]
    if not parts:
        return ""
    quoted = [f'"{w}"' for w in parts]
    quoted[-1] += "*"
    return " ".join(quoted)
