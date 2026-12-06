#!/usr/bin/env python3
"""(Re)build `<vehicule>/_index/bibliotheque.db`, the index the Garage application reads.

Tables: the parts/knowledge schema (`_index/schema.sql`, or `src/garage/schema.sql` when the vehicle has none), the
document catalogue (`document`), the full text page by page (`page_fts`, FTS5) and the parts catalogue (`epc`,
`epc_fts`, from `05_EPC/epc_megazip.csv` when present). Each section of a `.manuel.zip` is one document
(`<dir>/X.manuel.zip/EC.pdf`). The new base replaces the old one only once complete.

Usage: uv run python outils/build_index.py <dossier du véhicule>
"""

import csv
import os
import re
import sqlite3
import sys
from pathlib import Path

import pymupdf
from _common import INDEX, Source, all_documents, guess_lang, sample_pages, vehicle_parser

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "garage" / "schema.sql"
DB_NAME = "bibliotheque.db"
# Old FR/EN assemblies whose content is already covered by the sections. The FSM RM616E, the complete
# Diagnostics and the EWD342e are kept on purpose (new content).
SKIP = re.compile(r"tout-en-un|allege|all-in-one|1998-2007|98-07|SERVICE MANUAL|MANUEL ATELIER", re.I)
REF = re.compile(r"EWD\d{3}[A-Z]|RM\d{3,4}[A-Z]?")
FRENCH = (" le ", " la ", " les ", " des ", " est ")
ENGLISH = (" the ", " and ", " is ", " of ")
MIN_TEXT = 200  # below this many characters, the PDF is a scan without a text layer

CATALOGUE = """
CREATE TABLE document (
  id INTEGER PRIMARY KEY, family TEXT, relpath TEXT UNIQUE, filename TEXT,
  title TEXT, ref TEXT, lang TEXT, pages INTEGER, has_text INTEGER, size_mb REAL
);
CREATE VIRTUAL TABLE page_fts USING fts5(text, doc_id UNINDEXED, page UNINDEXED, tokenize='unicode61');
CREATE TABLE epc (groupe TEXT, ref TEXT, libelle TEXT);
CREATE VIRTUAL TABLE epc_fts USING fts5(groupe, ref, libelle, tokenize='unicode61');
"""


def load_epc(con: sqlite3.Connection, vroot: Path) -> int:
    path = vroot / "05_EPC" / "epc_megazip.csv"
    if not path.is_file():
        return 0
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        next(reader, None)
        rows = [(r[0], r[1], r[2] if len(r) > 2 else "") for r in reader if len(r) >= 2]
    con.executemany("INSERT INTO epc(groupe, ref, libelle) VALUES (?, ?, ?)", rows)
    con.executemany("INSERT INTO epc_fts(groupe, ref, libelle) VALUES (?, ?, ?)", rows)
    return len(rows)


def page_texts(doc: pymupdf.Document) -> list[str]:
    texts = []
    for page in doc:
        try:
            texts.append(page.get_text())
        except Exception:  # noqa: BLE001 - a damaged page must not stop the whole index
            texts.append("")
    return texts


def index_pdf(con: sqlite3.Connection, source: Source) -> int | None:
    """Catalogue one PDF or section and index its text: the number of pages with text, None if it cannot be opened."""
    try:
        doc = source.open()
    except Exception as exc:  # noqa: BLE001 - any unreadable file is reported and skipped
        print(f"  illisible, ignoré : {source.rel} ({exc})", file=sys.stderr)
        return None
    with doc:
        texts = page_texts(doc)
    sample = " ".join(texts[i] for i in sample_pages(len(texts)))
    ref = match.group(0) if (match := REF.search(sample)) else None
    pages = [(i + 1, t) for i, t in enumerate(texts) if t.strip()]
    has_text = sum(len(t) for _, t in pages) > MIN_TEXT
    cur = con.execute(
        "INSERT INTO document(family, relpath, filename, title, ref, lang, pages, has_text, size_mb)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            source.rel.split("/")[0],
            source.rel,
            source.name,
            source.title,
            ref,
            guess_lang(sample, FRENCH, ENGLISH),
            len(texts),
            int(has_text),
            round(source.size / 1048576, 1),
        ),
    )
    if not has_text:
        return 0
    con.executemany(
        "INSERT INTO page_fts(text, doc_id, page) VALUES (?, ?, ?)", [(t, cur.lastrowid, p) for p, t in pages]
    )
    return len(pages)


def build(vroot: Path) -> Path:
    db = vroot / INDEX / DB_NAME
    tmp = db.with_name(DB_NAME + ".tmp")
    tmp.unlink(missing_ok=True)
    schema = vroot / INDEX / "schema.sql"
    con = sqlite3.connect(tmp)
    try:
        con.executescript((schema if schema.is_file() else SCHEMA).read_text(encoding="utf-8"))
        con.executescript(CATALOGUE)
        if epc := load_epc(con, vroot):
            print(f"EPC chargé : {epc} références")
        docs = pages = skipped = 0
        for source in all_documents(vroot):
            if SKIP.search(source.name):
                skipped += 1
                continue
            indexed = index_pdf(con, source)
            if indexed is not None:
                docs += 1
                pages += indexed
        con.commit()
        scans = [r[0] for r in con.execute("SELECT relpath FROM document WHERE has_text = 0")]
    except BaseException:
        con.close()
        tmp.unlink(missing_ok=True)
        raise
    con.close()
    os.replace(tmp, db)
    print(f"Documents indexés : {docs} | pages plein texte : {pages} | manuels complets ignorés : {skipped}")
    if scans:
        print("Sans couche texte (scans) :", *scans, sep="\n  ")
    print("->", db)
    return db


def main(argv: list[str] | None = None) -> None:
    args = vehicle_parser(__doc__.splitlines()[0]).parse_args(argv)
    build(args.vehicule)


if __name__ == "__main__":
    main()
