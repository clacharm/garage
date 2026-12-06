"""Vehicles of the garage: folders with an `_index`, their SQLite index, their documents and the safe file lookup."""

import json
import os
import re
import sqlite3
import tomllib
from pathlib import Path

from pdfbundle import Bundle, BundleError, is_bundle_name, split_member_path

INDEX_DB = Path("_index") / "bibliotheque.db"
PRIVATE = re.compile(r"(^|/)(\.|_cache_megazip)")  # hidden files, caches


def vehicles(root: Path) -> list[str]:
    if not root.is_dir():
        return []
    return [
        d.name for d in sorted(root.iterdir()) if d.is_dir() and not d.name.startswith(".") and (d / "_index").is_dir()
    ]


def is_shared(name: str) -> bool:
    """`_Commun_…`: documentation common to every vehicle, shown apart from the vehicles."""
    return name.startswith("_")


def label(root: Path, name: str) -> str:
    """The name shown: `_index/nom.txt` when present (written by « Ajouter un véhicule »); otherwise a vehicle keeps its
    folder name and a shared folder takes the title of its README."""
    try:
        given = (root / name / "_index" / "nom.txt").read_text(encoding="utf-8").strip()
    except OSError:
        given = ""
    if given or not is_shared(name):
        return given or name
    try:
        first = (root / name / "README.md").read_text(encoding="utf-8").lstrip().splitlines()[0]
    except (OSError, IndexError):
        first = ""
    if first.startswith("# "):
        return first[2:].split(" (")[0].strip()
    return name.strip("_").replace("_", " ")


def info(vroot: Path) -> dict:
    """The identity of a vehicle (`vehicule.toml`), empty when missing or unreadable."""
    try:
        return tomllib.loads((vroot / "vehicule.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def owned(root: Path) -> list[dict]:
    """My vehicles (`possede = true`): folder, make, model and codes, to bring their makes and manuals forward."""
    found = []
    for name in vehicles(root):
        data = info(root / name)
        if is_shared(name) or not data.get("possede"):
            continue
        found.append(
            {
                "folder": name,
                "label": str(data.get("nom") or name),
                "marque": str(data.get("marque") or ""),
                "modele": str(data.get("modele") or ""),
                "codes": [str(c) for c in data.get("codes", []) if c],
            }
        )
    return found


def vehicle_root(root: Path, veh: str) -> Path | None:
    """The folder of a known vehicle; a name that is not in the list never reaches the disk."""
    return root / veh if veh in vehicles(root) else None


def connect(vroot: Path) -> sqlite3.Connection | None:
    """The index of a vehicle, read only (None while it has not been built)."""
    path = vroot / INDEX_DB
    if not path.is_file():
        return None
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def scalar(con: sqlite3.Connection, sql: str) -> int:
    try:
        return con.execute(sql).fetchone()[0]
    except sqlite3.Error:
        return 0


def counts(vroot: Path) -> dict[str, int]:
    con = connect(vroot)
    if con is None:
        return {"documents": 0, "pages": 0, "epc": 0, "built": False}
    with con:
        return {
            "built": True,
            "documents": scalar(con, "SELECT COUNT(*) FROM document"),
            "pages": scalar(con, "SELECT COUNT(*) FROM page_fts"),
            "epc": scalar(con, "SELECT COUNT(*) FROM epc"),
        }


def families(vroot: Path) -> list[str]:
    con = connect(vroot)
    if con is None:
        return []
    with con:
        try:
            return [r[0] for r in con.execute("SELECT DISTINCT family FROM document ORDER BY 1")]
        except sqlite3.Error:
            return []


def safe_file(vroot: Path, rel: str) -> Path | None:
    """A file inside the vehicle folder: no escape through `..` or a link, no hidden file."""
    base = vroot.resolve()
    full = (base / rel).resolve()
    if not full.is_file() or not full.is_relative_to(base):
        return None
    return None if PRIVATE.search(full.relative_to(base).as_posix()) else full


def safe_section(vroot: Path, rel: str) -> tuple[Path, str] | None:
    """A section of a `.manuel.zip` inside the vehicle (`<dir>/X.manuel.zip/EC.pdf`): the archive and the section name.

    Only the sections listed in the manifest are reachable, never the manifest or another member."""
    split = split_member_path(rel)
    if split is None:
        return None
    archive = safe_file(vroot, split[0])
    if archive is None or not is_bundle_name(archive.name):
        return None
    try:
        with Bundle(archive) as bundle:
            return archive, bundle.part(split[1]).file
    except BundleError:
        return None


def read_section(archive: Path, part: str) -> bytes:
    with Bundle(archive) as bundle:
        return bundle.read(part)


def document_exists(vroot: Path, rel: str) -> bool:
    return safe_file(vroot, rel) is not None or safe_section(vroot, rel) is not None


def bundle_sections(path: Path) -> list[str]:
    """The section names of an archive; none when it is damaged (it is then left out, not shown as an error)."""
    try:
        with Bundle(path) as bundle:
            return [part.file for part in bundle.parts]
    except BundleError:
        return []


def epc_groups(vroot: Path) -> list[dict]:
    path = vroot / "05_EPC" / "epc_groups.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def all_documents(vroot: Path) -> list[str]:
    """Every PDF of the vehicle, each section of a `.manuel.zip` counted as one (`<dir>/X.manuel.zip/EC.pdf`)."""
    found = []
    for dirpath, dirnames, filenames in os.walk(vroot):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "_cache_megazip"]
        for f in filenames:
            if f.startswith("."):
                continue
            rel = (Path(dirpath) / f).relative_to(vroot).as_posix()
            if f.lower().endswith(".pdf"):
                found.append(rel)
            elif is_bundle_name(f):
                found += [f"{rel}/{part}" for part in bundle_sections(Path(dirpath) / f)]
    return sorted(found)


REFERENCE = re.compile(r"\b((?:RM|BRM|NCF|EWD|SDS)\d{3,4}[A-Z]?)\b")
FAMILY_NAMES = {
    "01_Repair_Manual": "Manuels de réparation",
    "02_Engine": "Moteur",
    "03_EWD": "Schémas électriques (EWD)",
    "04_NCF": "Nouveautés du modèle (NCF)",
    "05_EPC": "Catalogue de pièces (EPC)",
    "06_TSB": "Bulletins techniques (TSB)",
    "07_Diagnostics": "Diagnostic",
    "08_Body": "Carrosserie",
    "09_Owner": "Manuel du propriétaire",
    "10_Accessories": "Accessoires",
    "11_Suppliers": "Fournisseurs",
    "12_Community": "Documentation communautaire",
    "_traductions_FR": "Traductions françaises",
}


def facts(vroot: Path) -> dict[str, dict]:
    """What the index knows of each document: pages and language, by path."""
    con = connect(vroot)
    if con is None:
        return {}
    with con:
        try:
            rows = con.execute("SELECT relpath, pages, lang FROM document").fetchall()
        except sqlite3.Error:
            return {}
    return {r["relpath"]: {"pages": r["pages"], "lang": r["lang"]} for r in rows}


def references(vroot: Path) -> dict[str, str]:
    """Reference codes found in document names (RM616E, NCF258E, EWD342F…) → the document carrying it: the original
    rather than a translation, then the one with the most pages (the complete manual rather than an extract)."""
    pages = {rel: f.get("pages") or 0 for rel, f in facts(vroot).items()}
    best: dict[str, tuple[tuple[bool, int], str]] = {}
    for rel in all_documents(vroot):
        for code in REFERENCE.findall(Path(rel).name.upper()):
            rank = (not rel.startswith("_traductions_FR"), pages.get(rel, 0))
            if code not in best or rank > best[code][0]:
                best[code] = (rank, rel)
    return {code: rel for code, (_, rel) in best.items()}


def normalise(name: str) -> str:
    """A document name without its language and version marks, to pair an English file with its French translation."""
    base = Path(name).stem.lower()
    base = re.sub(r"\((?:fr|en)[^)]*\)|\bfr\b|\ben\b|traduit|complet|extrait|fsm|rm\d+\w*", " ", base)
    return re.sub(r"[^a-z0-9]+", " ", base).strip()


def pairs(vroot: Path) -> dict[str, list[dict]]:
    """Documents by family, each with its English file and/or its French translation (`_traductions_FR`)."""
    groups: dict[tuple[str, str], dict] = {}
    for rel in all_documents(vroot):
        parts = rel.split("/")
        french = parts[0] == "_traductions_FR"
        family = parts[1] if french and len(parts) > 1 else parts[0]
        group = groups.setdefault((family, normalise(rel)), {"family": family, "en": None, "fr": None, "key": ""})
        group["key"] = normalise(rel)
        group["fr" if french else "en"] = rel
    by_family: dict[str, list[dict]] = {}
    for group in groups.values():
        group["label"] = Path(group["en"] or group["fr"]).name
        by_family.setdefault(group["family"], []).append(group)
    return {fam: sorted(items, key=lambda g: g["key"]) for fam, items in sorted(by_family.items())}
