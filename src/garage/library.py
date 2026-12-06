"""The Bibliothèque app seen from the Garage: its `library.db`, read only.

The books and manufacturer manuals stay in the Bibliothèque (Dropbox `Bibliotheque_Cedric`); the Garage lists the
manuals by make and opens a PDF straight from its place. Nothing is copied, nothing is written.
"""

import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

from pdfbundle import Bundle, BundleError

SHELF = "Auto/Manuels-constructeurs/"


def db_path() -> Path | None:
    """GARAGE_BIBLIOTHEQUE_DB, else the most recent of the usual places (standalone app, development copy)."""
    if env := os.environ.get("GARAGE_BIBLIOTHEQUE_DB"):
        return Path(env).expanduser()
    home = Path.home()
    if sys.platform == "darwin":
        candidates = [home / "Library" / "Application Support" / "Bibliotheque" / "library.db"]
    else:
        share = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
        candidates = [share / "bibliotheque" / "library.db"]
    candidates.append(home / "PROJET_INFO" / "bibliotheque" / "data" / "library.db")
    found = [c for c in candidates if c.is_file()]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def connect() -> sqlite3.Connection | None:
    path = db_path()
    if path is None or not path.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    con.row_factory = sqlite3.Row
    return con


def file_link(file_id: int) -> str:
    return f"/bibliotheque/fichier/{file_id}"


@dataclass(frozen=True)
class Make:
    name: str
    count: int


def makes() -> list[Make] | None:
    """The makes of the manufacturer-manual shelf (None when the Bibliothèque cannot be read)."""
    con = connect()
    if con is None:
        return None
    try:
        rows = con.execute("SELECT category, COUNT(*) FROM works WHERE category LIKE ? GROUP BY 1", [SHELF + "%"])
        counts: dict[str, int] = {}
        for category, count in rows:
            name = category.rsplit("/", 1)[-1]
            counts[name] = counts.get(name, 0) + count
    except sqlite3.Error:
        return None
    finally:
        con.close()
    return [Make(name, counts[name]) for name in sorted(counts, key=str.lower)]


def manuals(make: str) -> list[dict] | None:
    """The manuals of one make: title, year and their PDF files (several for a manual in chapters)."""
    con = connect()
    if con is None:
        return None
    try:
        works = con.execute(
            "SELECT id, title, author, year FROM works WHERE category LIKE ? AND category LIKE ? ORDER BY title",
            [SHELF + "%", "%/" + make],
        ).fetchall()
        found = []
        for work in works:
            files = con.execute(
                "SELECT id, part, lower(ext) AS ext, path FROM files"
                " WHERE work_id = ? AND lower(ext) IN ('.pdf', '.manuel.zip') ORDER BY part_order, id",
                [work["id"]],
            ).fetchall()
            links = []
            for f in files:
                if f["ext"] == ".pdf":
                    links.append({"label": f["part"] or "PDF", "link": file_link(f["id"])})
                else:  # a manual in sections (.manuel.zip): one link per section, in reading order
                    links += [
                        {"label": label, "link": section_link(f["id"], pos)}
                        for pos, label in sections(con, f["id"], f["path"])
                    ]
            found.append({"title": work["title"], "year": work["year"], "files": links})
    except sqlite3.Error:
        return None
    finally:
        con.close()
    return found


def section_link(file_id: int, pos: int) -> str:
    return f"/bibliotheque/fichier/{file_id}/section/{pos}"


def sections(con: sqlite3.Connection, file_id: int, path: str) -> list[tuple[int, str]]:
    """The sections of a .manuel.zip: from library.db when it lists them, else from the archive's manifest."""
    try:
        rows = con.execute("SELECT pos, label FROM sections WHERE file_id = ? ORDER BY pos", [file_id]).fetchall()
        if rows:
            return [(r[0], r[1]) for r in rows]
    except sqlite3.Error:
        pass
    try:
        with Bundle(Path(path)) as bundle:
            return [(i, part.label) for i, part in enumerate(bundle.parts)]
    except BundleError:
        return []


def section_bytes(file_id: int, pos: int) -> bytes | None:
    """One section of a Bibliothèque .manuel.zip, read from the archive (nothing extracted to disk)."""
    con = connect()
    if con is None:
        return None
    try:
        row = con.execute("SELECT path, ext FROM files WHERE id = ?", [file_id]).fetchone()
    except sqlite3.Error:
        return None
    finally:
        con.close()
    if row is None or str(row["ext"]).lower() != ".manuel.zip" or not Path(row["path"]).is_file():
        return None
    try:
        with Bundle(Path(row["path"])) as bundle:
            if not 0 <= pos < len(bundle.parts):
                return None
            return bundle.read(bundle.parts[pos].file)
    except BundleError:
        return None


def first_pdf(con: sqlite3.Connection, work_id: int) -> str:
    row = con.execute(
        "SELECT id FROM files WHERE work_id = ? AND lower(ext) = '.pdf' ORDER BY part_order, id LIMIT 1", [work_id]
    ).fetchone()
    return file_link(row[0]) if row else ""


def pdf_path(file_id: int) -> Path | None:
    """The PDF of a Bibliothèque file, if it is a PDF and still there; nothing else is ever served."""
    con = connect()
    if con is None:
        return None
    try:
        row = con.execute("SELECT path, ext FROM files WHERE id = ?", [file_id]).fetchone()
    except sqlite3.Error:
        return None
    finally:
        con.close()
    if row is None or str(row["ext"]).lower() != ".pdf":
        return None
    path = Path(row["path"])
    return path if path.suffix.lower() == ".pdf" and path.is_file() else None
