"""Add a PDF (manual, notice) to a vehicle from the app: file it in a family folder and put its text in the vehicle's
full-text index (`_index/bibliotheque.db`, the tables `document` and `page_fts` that `outils/build_index.py` builds).

The text comes from `pdftotext` (poppler, already needed for the invoices), one page per form feed. A scan without a
text layer is filed and listed, but not searchable (OCR of a whole manual would take too long here).
"""

import re
import sqlite3
from pathlib import Path

from garage import factures, ocr
from garage.vehicles import INDEX_DB

FRENCH = "_traductions_FR"
INDEX_TABLES = """
CREATE TABLE IF NOT EXISTS document (
  id INTEGER PRIMARY KEY, family TEXT, relpath TEXT UNIQUE, filename TEXT,
  title TEXT, ref TEXT, lang TEXT, pages INTEGER, has_text INTEGER, size_mb REAL
);
CREATE VIRTUAL TABLE IF NOT EXISTS page_fts USING fts5(text, doc_id UNINDEXED, page UNINDEXED, tokenize='unicode61');
CREATE TABLE IF NOT EXISTS epc (groupe TEXT, ref TEXT, libelle TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS epc_fts USING fts5(groupe, ref, libelle, tokenize='unicode61');
"""
REF = re.compile(r"EWD\d{3}[A-Z]|RM\d{3,4}[A-Z]?")
FR_WORDS, EN_WORDS = (" le ", " la ", " les ", " des ", " est "), (" the ", " and ", " is ", " of ")


def families(vroot: Path) -> list[str]:
    """The document folders of a vehicle (01_Repair_Manual…, or the folders of the shared documentation)."""
    return sorted(d.name for d in vroot.iterdir() if d.is_dir() and not d.name.startswith((".", "_")))


def store(vroot: Path, family: str, filename: str, data: bytes, french: bool = False) -> str:
    """Save the PDF in its family (or its French translation folder), never over a file; its path in the vehicle."""
    if family not in families(vroot):
        raise ocr.Unreadable("Famille inconnue.")
    name = factures.safe_name(filename)
    if Path(name).suffix != ".pdf" or not data.startswith(b"%PDF"):
        raise ocr.Unreadable("Seuls les PDF s'ajoutent aux documents.")
    folder = vroot / FRENCH / family if french else vroot / family
    folder.mkdir(parents=True, exist_ok=True)
    target, n = folder / name, 1
    while target.exists():
        n += 1
        target = folder / f"{Path(name).stem} ({n}).pdf"
    target.write_bytes(data)
    return target.relative_to(vroot).as_posix()


def pages_text(path: Path) -> list[str]:
    exe = ocr.tool("pdftotext")
    if exe is None:
        raise ocr.Unreadable(f"pdftotext n'est pas installé ({ocr.INSTALL}).")
    text = ocr._run([exe, str(path), "-"], timeout=600)
    pages = text.split("\f")
    return pages[:-1] if pages and not pages[-1].strip() else pages


def language(pages: list[str]) -> str:
    sample = " ".join(pages[i] for i in sorted({0, len(pages) // 4, len(pages) // 2}) if i < len(pages)).lower()
    fr, en = sum(sample.count(w) for w in FR_WORDS), sum(sample.count(w) for w in EN_WORDS)
    return "FR" if fr > en else ("EN" if en > fr else "?")


def index(vroot: Path, rel: str) -> dict:
    """Put one PDF of the vehicle in its index (replacing an older entry of the same file)."""
    path = vroot / rel
    pages = pages_text(path)
    filled = [(n, t) for n, t in enumerate(pages, 1) if t.strip()]
    has_text = int(sum(len(t) for _, t in filled) > 200)
    ref = REF.search(" ".join(pages[:3]))
    db = vroot / INDEX_DB
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db, timeout=10)
    try:
        con.executescript(INDEX_TABLES)
        old = con.execute("SELECT id FROM document WHERE relpath = ?", [rel]).fetchone()
        if old:
            con.execute("DELETE FROM page_fts WHERE doc_id = ?", [old[0]])
            con.execute("DELETE FROM document WHERE id = ?", [old[0]])
        cur = con.execute(
            "INSERT INTO document (family, relpath, filename, title, ref, lang, pages, has_text, size_mb)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                rel.split("/")[0],
                rel,
                path.name,
                path.stem,
                ref.group(0) if ref else None,
                language(pages),
                len(pages),
                has_text,
                round(path.stat().st_size / 1048576, 1),
            ],
        )
        if has_text:
            con.executemany(
                "INSERT INTO page_fts (text, doc_id, page) VALUES (?, ?, ?)", [(t, cur.lastrowid, n) for n, t in filled]
            )
        con.commit()
    finally:
        con.close()
    return {"pages": len(pages), "searchable": bool(has_text), "lang": language(pages)}
