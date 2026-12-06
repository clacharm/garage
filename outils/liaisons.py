#!/usr/bin/env python3
"""Map component -> documents of a vehicle (`_index/LIAISONS.md`), generated from its full-text index.

For each component or system: where it is documented (RM, EWD, RTA, diagnostics, fiches), with the page number.
Anti-invention: only links to real pages of the library. Run it again after each `build_index.py`.

Usage: uv run python outils/liaisons.py <dossier du véhicule>
"""

import sqlite3
import sys
from pathlib import Path

from _common import INDEX, vehicle_parser

# component -> (FTS query, related fiche if any)
COMPONENTS = [
    (
        "Blocage différentiel central",
        'différentiel AND central OR "center differential"',
        "Blocage_differentiel_central.md",
    ),
    (
        "Blocage différentiel arrière",
        '"differential lock" OR (blocage AND arrière)',
        "Blocage_differentiel_arriere_B20N.md",
    ),
    ("Boîte de transfert VF4BM", '"VF4" OR (transfert) OR transfer', "Boite_transfert_VF4BM.md"),
    ("Boîte automatique A750F", '"A750"', "Boite_automatique_A750F.md"),
    ("Turbocompresseur", "turbo OR turbocompresseur OR turbocharger", "Turbo.md"),
    (
        "Injection / pompe HP",
        '("injection pump" OR "rampe d\'injection" OR "common rail" OR "high pressure")',
        "Injection_pompe_1HD-FTE.md",
    ),
    ("Préchauffage (bougies)", 'préchauffage OR glow OR "glow plug"', "Prechauffage.md"),
    ("ABS", '"ABS"', "ABS.md"),
    ("VSC", '"VSC"', "VSC.md"),
    ("Direction assistée", '("direction assistée" OR "power steering")', "Direction_assistee.md"),
    ("Pont avant / pivot", '(pivot OR fusée OR knuckle OR "front axle")', "Pont_avant_pivot_fusee.md"),
    ("Climatisation", '(climatisation OR "air conditioning" OR "A/C")', "Climatisation.md"),
    ("Body ECU", '("body ECU" OR "body control")', "Body_ECU.md"),
    ("Alternateur / charge", "(alternateur OR alternator OR charging)", None),
    ("Démarreur", "(démarreur OR starter)", None),
    ("SRS / airbag", '(airbag OR "SRS" OR "supplemental restraint")', None),
    ("Refroidissement", "(refroidissement OR cooling OR radiateur OR radiator)", None),
    ("Suspension pilotée (AHC/TEMS)", '("AHC" OR "TEMS" OR "suspension pilotée" OR "height control")', None),
]
FAMILY_ORDER = [
    "_fiches",
    "01_Repair_Manual",
    "02_Engine",
    "03_EWD",
    "04_NCF",
    "06_TSB",
    "07_Diagnostics",
    "08_Body",
    "09_Owner",
    "12_Community",
]


def top_by_family(con: sqlite3.Connection, query: str, per_family: int = 2) -> dict[str, list[sqlite3.Row]]:
    rows = con.execute(
        """SELECT d.family, d.filename, f.page FROM page_fts f JOIN document d ON d.id = f.doc_id
           WHERE page_fts MATCH ? ORDER BY bm25(page_fts) LIMIT 400""",
        [query],
    ).fetchall()
    by_family: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        hits = by_family.setdefault(row["family"], [])
        if len(hits) < per_family:
            hits.append(row)
    return by_family


def section(con: sqlite3.Connection, vroot: Path, name: str, query: str, fiche: str | None) -> list[str]:
    out = [f"## {name}"]
    if fiche and (vroot / "_fiches" / fiche).is_file():
        out.append(f"→ Fiche technique : [`_fiches/{fiche}`](../_fiches/{fiche})")
    try:
        by_family = top_by_family(con, query)
    except sqlite3.Error as exc:
        return [*out, f"*requête ignorée ({exc})*", ""]
    if not by_family:
        return [*out, "*(aucun résultat)*", ""]
    families = [f for f in FAMILY_ORDER if f in by_family] + [f for f in by_family if f not in FAMILY_ORDER]
    for family in families:
        refs = ", ".join(f"{r['filename']} p.{r['page']}" for r in by_family[family])
        out.append(f"- **{family}** — {refs}")
    return [*out, ""]


def main(argv: list[str] | None = None) -> None:
    vroot = vehicle_parser(__doc__.splitlines()[0]).parse_args(argv).vehicule
    db = vroot / INDEX / "bibliotheque.db"
    if not db.is_file():
        sys.exit(f"Pas d'index pour {vroot.name} : lancer d'abord outils/build_index.py {vroot}")
    out = [
        "# Liaisons entre documents — carte composant → documentation",
        "",
        "Générée automatiquement (`outils/liaisons.py`) depuis l'index plein texte (`_index/bibliotheque.db`).",
        "Chaque entrée pointe vers des **pages réelles** de la bibliothèque (principe anti-invention).",
        "Ouvrir les PDF à la bonne page : recherche de l'application Garage.",
        "",
    ]
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    with con:
        for name, query, fiche in COMPONENTS:
            out += section(con, vroot, name, query, fiche)
    con.close()
    (vroot / INDEX / "LIAISONS.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Écrit : {vroot / INDEX / 'LIAISONS.md'} ({len(COMPONENTS)} composants)")


if __name__ == "__main__":
    main()
