#!/usr/bin/env python3
"""Full-text search in the index of a vehicle, from the terminal.

Usage:
  uv run python outils/recherche.py <dossier du véhicule> "blocage differentiel central"
  uv run python outils/recherche.py <dossier du véhicule> "A750F" --famille 01_Repair_Manual
  uv run python outils/recherche.py <dossier du véhicule> "VSC" --langue FR --max 15

FTS5 syntax: "exact phrase", wordA AND wordB, wordA OR wordB, prefix*.
"""

import sqlite3
import sys
from pathlib import Path

from _common import INDEX, vehicle_parser

SQL = """
SELECT d.family, d.relpath, f.page, d.lang, snippet(page_fts, 0, '»', '«', ' … ', 12) AS extract
FROM page_fts f JOIN document d ON d.id = f.doc_id
WHERE page_fts MATCH ?
"""


def search(vroot: Path, query: str, family: str | None, lang: str | None, limit: int) -> list[tuple]:
    db = vroot / INDEX / "bibliotheque.db"
    if not db.is_file():
        sys.exit(f"Pas d'index pour {vroot.name} : lancer d'abord outils/build_index.py {vroot}")
    sql, params = SQL, [query]
    if family:
        sql += " AND d.family = ?"
        params.append(family)
    if lang:
        sql += " AND d.lang = ?"
        params.append(lang.upper())
    sql += " ORDER BY bm25(page_fts) LIMIT ?"
    params.append(limit)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return con.execute(sql, params).fetchall()
    except sqlite3.OperationalError as exc:
        sys.exit(f"Requête invalide : {query} ({exc})")
    finally:
        con.close()


def main(argv: list[str] | None = None) -> None:
    parser = vehicle_parser(__doc__.splitlines()[0])
    parser.add_argument("query", help="termes recherchés (syntaxe FTS5)")
    parser.add_argument("--famille", help="ex. 03_EWD")
    parser.add_argument("--langue", help="FR ou EN")
    parser.add_argument("--max", type=int, default=25)
    args = parser.parse_args(argv)
    rows = search(args.vehicule, args.query, args.famille, args.langue, args.max)
    if not rows:
        print("Aucun résultat pour :", args.query)
        return
    print(f"{len(rows)} résultat(s) pour « {args.query} » :\n")
    for family, rel, page, lang, extract in rows:
        print(f"[{family}] {Path(rel).name} — p.{page} ({lang})")
        print(f"    {' '.join(extract.split())}")
        print(f"    → {rel}\n")


if __name__ == "__main__":
    main()
