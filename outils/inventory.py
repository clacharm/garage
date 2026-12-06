#!/usr/bin/env python3
"""Inventory of every PDF of a vehicle: `_index/inventaire.csv` and `_index/INVENTAIRE.md`.

Unlike the index, the inventory lists every PDF, the old assemblies included; each section of a `.manuel.zip` is
one line.

Usage: uv run python outils/inventory.py <dossier du véhicule>
"""

import csv
from collections import Counter
from pathlib import Path

from _common import INDEX, Source, all_documents, guess_lang, sample_pages, vehicle_parser

FIELDS = ["fam", "rel", "name", "pages", "size", "text", "toc", "lang", "enc"]
FRENCH = (" le ", " la ", " les ", " des ", " et ", " est ", " du ")
ENGLISH = (" the ", " and ", " is ", " of ", " to ", " for ")
MIN_TEXT = 200


def describe(source: Source) -> dict:
    rel = source.rel
    row = {"fam": rel.split("/")[0], "rel": rel, "name": source.name, "size": round(source.size / 1048576, 1)}
    try:
        with source.open() as doc:
            count = doc.page_count
            spread = sorted({0, count // 4, count // 2, 3 * count // 4, count - 1} & set(range(count)))
            chars = sum(len(doc[i].get_text()) for i in spread)
            sample = " ".join(doc[i].get_text() for i in sample_pages(count))
            row |= {
                "pages": count,
                "text": "oui" if chars > MIN_TEXT else "NON (scan)",
                "toc": len(doc.get_toc()),
                "lang": guess_lang(sample, FRENCH, ENGLISH),
                "enc": "oui" if doc.is_encrypted else "non",
            }
    except Exception:  # noqa: BLE001 - an unreadable PDF still appears in the inventory
        row |= {"pages": 0, "text": "NON (scan)", "toc": 0, "lang": "?", "enc": "non"}
    return row


def write(vroot: Path, rows: list[dict]) -> None:
    with (vroot / INDEX / "inventaire.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    lines = [
        f"# Inventaire de la bibliothèque {vroot.name}",
        "",
        f"Généré automatiquement (`outils/inventory.py`) — {len(rows)} PDF.",
        "",
        "| Famille | Fichier | Pages | Mo | Texte sélectionnable | Signets | Langue | Chiffré |",
        "|---|---|---:|---:|---|---:|---|---|",
    ]
    lines += [
        "| " + " | ".join(str(r[f]) for f in FIELDS if f != "name") + " |"
        for r in sorted(rows, key=lambda r: (r["fam"], r["rel"]))
    ]
    (vroot / INDEX / "INVENTAIRE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    vroot = vehicle_parser(__doc__.splitlines()[0]).parse_args(argv).vehicule
    rows = [describe(source) for source in all_documents(vroot)]
    write(vroot, rows)
    print(f"{len(rows)} PDF inventoriés")
    docs, pages = Counter(r["fam"] for r in rows), Counter()
    for r in rows:
        pages[r["fam"]] += r["pages"]
    for fam in sorted(docs):
        print(f"  {fam}: {docs[fam]} PDF, {pages[fam]} pages")


if __name__ == "__main__":
    main()
