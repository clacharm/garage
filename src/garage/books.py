"""Books of the garage: the catalogue `_livres/catalogue.toml`, each book present or absent.

A book is present when it is found in the Bibliothèque app (its `library.db`, read only) or in the index of a vehicle
of the garage: by ISBN, or by title (the words of the main title all there, the best candidate by the words of the full
title). The catalogue can force it: `trouve = ["where it is"]` (present, shown as is) or `absent = true` (a false
friend). The files themselves stay where they are (Bibliothèque or Garage): this page only says where.
"""

import re
import sqlite3
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from garage import library, vehicles

CATALOGUE = Path("_livres") / "catalogue.toml"
STOPWORDS = {
    "a",
    "an",
    "and",
    "of",
    "the",
    "for",
    "to",
    "in",
    "on",
    "with",
    "le",
    "la",
    "les",
    "l",
    "d",
    "de",
    "des",
    "du",
    "et",
    "en",
    "pour",
    "au",
    "aux",
    "un",
    "une",
    "sur",
    "dans",
    "par",
    "tome",
    "volume",
    "vol",
    "edition",
    "ed",
}
MAX_PLACES = 3


@dataclass(frozen=True)
class Place:
    place: str  # "Bibliothèque › Auto", "Garage › HDJ100", or what the catalogue says
    title: str = ""
    link: str = ""  # a page of the Garage, when the book is in the garage


@dataclass
class Book:
    id: str
    rubrique: str
    titre: str
    auteurs: list[str] = field(default_factory=list)
    editeur: str = ""
    edition: str = ""
    langue: str = ""
    niveau: str = ""
    priorite: str = ""
    format: str = ""
    statut_codex: str = ""
    acces: str = ""  # how to get it when absent: libre, institutionnel, pret, achat, inconnu
    isbn: list[str] = field(default_factory=list)
    liens: list[dict[str, str]] = field(default_factory=list)
    vehicules: list[str] = field(default_factory=list)
    note: str = ""
    trouve: list[str] = field(default_factory=list)
    absent: bool = False
    where: list[Place] = field(default_factory=list)

    @property
    def present(self) -> bool:
        return bool(self.where)

    @property
    def access_label(self) -> str:
        return ACCESS.get(self.acces, self.acces)

    @property
    def safe_links(self) -> list[dict[str, str]]:
        """Only web links: a catalogue edited by hand must not inject `javascript:` into the page."""
        return [
            {"label": str(link.get("label") or link.get("url")), "url": str(link["url"])}
            for link in self.liens
            if isinstance(link, dict) and str(link.get("url", "")).startswith(("https://", "http://"))
        ]


ACCESS = {
    "libre": "🆓 libre et gratuit",
    "institutionnel": "🏛️ accès Lyon 1 à vérifier",
    "pret": "📖 prêt Open Library",
    "achat": "🛒 à acheter",
    "inconnu": "❓ source inconnue",
}


class CatalogueError(Exception):
    pass


def load(root: Path) -> list[Book]:
    path = root / CATALOGUE
    if not path.is_file():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        known = set(Book.__dataclass_fields__) - {"where"}
        return [Book(**{k: v for k, v in entry.items() if k in known}) for entry in data.get("livre", [])]
    except (OSError, tomllib.TOMLDecodeError, TypeError) as exc:
        raise CatalogueError(f"catalogue.toml illisible : {exc}") from exc


def words(text: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return {w for w in re.split(r"[^a-z0-9]+", plain) if len(w) > 1 and w not in STOPWORDS and not w.isdigit()}


def main_title(title: str) -> str:
    """The title without its subtitle (after `:`, ` – `, ` - `)."""
    return re.split(r"\s*(?::|\s[–—-]\s)", title, maxsplit=1)[0]


def digits(isbn: str) -> str:
    return re.sub(r"[^0-9Xx]", "", isbn).upper()


@dataclass(frozen=True)
class Candidate:
    words: frozenset[str]
    isbns: frozenset[str]
    place: Place


def library_candidates() -> list[Candidate]:
    con = library.connect()
    if con is None:
        return []
    try:
        rows = con.execute("SELECT id, title, coalesce(author, ''), category, coalesce(isbn, '') FROM works").fetchall()
    except sqlite3.Error:
        con.close()
        return []
    try:  # the PDF to open: optional, an older base without files still gives the status
        links = {
            work: library.file_link(file_id)
            for work, file_id in con.execute(
                "SELECT work_id, min(id) FROM files WHERE lower(ext) = '.pdf' GROUP BY work_id"
            )
        }
    except sqlite3.Error:
        links = {}
    finally:
        con.close()
    return [
        Candidate(
            frozenset(words(f"{title} {author}")),
            frozenset(d for d in (digits(i) for i in re.split(r"[,; ]+", isbn)) if d),
            Place(f"Bibliothèque › {category}", f"{title} — {author}" if author else title, links.get(work_id, "")),
        )
        for work_id, title, author, category, isbn in rows
    ]


def garage_candidates(root: Path) -> list[Candidate]:
    found = []
    for veh in vehicles.vehicles(root):
        con = vehicles.connect(root / veh)
        if con is None:
            continue
        with con:
            try:
                rows = con.execute("SELECT relpath, coalesce(title, filename) FROM document").fetchall()
            except sqlite3.Error:
                continue
        for rel, title in rows:
            link = f"/v/{quote(veh)}/pdf?path={quote(rel)}"
            found.append(Candidate(frozenset(words(rel)), frozenset(), Place(f"Garage › {veh}", title, link)))
    return found


def locate(book: Book, candidates: list[Candidate]) -> list[Place]:
    if book.absent:
        return []
    if book.trouve:
        return [Place(str(t)) for t in book.trouve]
    isbns = {digits(i) for i in book.isbn}
    by_isbn = [c.place for c in candidates if isbns & c.isbns]
    if by_isbn:
        return by_isbn[:MAX_PLACES]
    core, full = words(main_title(book.titre)), words(book.titre)
    if (code := re.search(r"\(([^)]*\d[^)]*)\)\s*$", book.titre)) and words(code[1]):
        core = words(code[1])  # "Automatic Transmission Repair Manual (A442F)": the code is enough
    if not core:
        return []
    scored = [(len(full & c.words), c.place) for c in candidates if core <= c.words]
    if not scored:
        return []
    best = max(score for score, _ in scored)
    return [place for score, place in scored if score == best][:MAX_PLACES]


def with_status(root: Path) -> list[Book]:
    books = load(root)
    if not books:
        return []
    candidates = library_candidates() + garage_candidates(root)
    for book in books:
        book.where = locate(book, candidates)
    return books
