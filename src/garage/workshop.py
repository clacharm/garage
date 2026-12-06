"""The workshop: the basket of PDF pages set aside in the reader, and the log book of each vehicle.

Basket: `<data>/_garage/panier/` (`panier.json` + one PNG per page, rendered by the reader in the browser).
Log book: `<vehicle>/_vehicule/carnet/<date>-<title>/fiche.md`, a TOML header between `+++` lines (title, type, date,
km, status, cost) and the Markdown text; photos and set-aside pages in its `images/` folder. Plain files: readable and
editable without the app, synchronised by Dropbox.
"""

import json
import os
import re
import secrets
import shutil
import tomllib
import unicodedata
from dataclasses import dataclass
from datetime import date as Date
from pathlib import Path

from garage import reader

BASKET = Path("_garage") / "panier"
ITEM_ID = re.compile(r"^[0-9a-f]{12}$")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
CARNET = Path("_vehicule") / "carnet"
SLUG = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]{1,60}$")
TYPES = ["réparation", "entretien", "diagnostic", "modification"]
STATUSES = ["ouverte", "close"]
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic"}
MAX_UPLOAD = 30 * 1024 * 1024


class WorkshopError(ValueError):
    pass


def write_atomic(path: Path, data: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    if isinstance(data, str):
        tmp.write_text(data, encoding="utf-8")
    else:
        tmp.write_bytes(data)
    os.replace(tmp, path)


def slugify(text: str, limit: int = 60) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:limit].strip("-") or "sans-titre"


# ------------------------------------------------------------------------------------------------ basket


def basket_items(root: Path) -> list[dict]:
    try:
        items = json.loads((root / BASKET / "panier.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [i for i in items if isinstance(i, dict) and ITEM_ID.match(str(i.get("id", "")))]


def _save_basket(root: Path, items: list[dict]) -> None:
    write_atomic(root / BASKET / "panier.json", json.dumps(items, ensure_ascii=False, indent=1))


def add_to_basket(root: Path, src: str, page: int, title: str, png: bytes) -> dict:
    if not reader.valid(src):
        raise WorkshopError("Source refusée")
    if not png.startswith(PNG_MAGIC) or len(png) > MAX_UPLOAD:
        raise WorkshopError("Image refusée (PNG attendu)")
    item = {
        "id": secrets.token_hex(6),
        "src": src,
        "page": max(1, int(page)),
        "titre": title.strip()[:200] or "Document",
        "date": Date.today().isoformat(),
    }
    write_atomic(root / BASKET / f"{item['id']}.png", png)
    _save_basket(root, [*basket_items(root), item])
    return item


def basket_image(root: Path, item_id: str) -> Path | None:
    if not ITEM_ID.match(item_id):
        return None
    path = root / BASKET / f"{item_id}.png"
    return path if path.is_file() else None


def basket_item(root: Path, item_id: str) -> dict | None:
    return next((i for i in basket_items(root) if i["id"] == item_id), None)


def remove_from_basket(root: Path, item_id: str) -> None:
    _save_basket(root, [i for i in basket_items(root) if i["id"] != item_id])
    if path := basket_image(root, item_id):
        path.unlink(missing_ok=True)


# ------------------------------------------------------------------------------------------------ log book


@dataclass
class Entry:
    slug: str
    titre: str
    type: str = "réparation"
    date: str = ""
    km: int | None = None
    statut: str = "ouverte"
    cout: float = 0.0
    texte: str = ""

    @property
    def folder(self) -> str:
        return (CARNET / self.slug).as_posix()

    @property
    def km_label(self) -> str:
        return f"{self.km:,} km".replace(",", " ") if self.km is not None else ""

    @property
    def cout_label(self) -> str:
        return f"{self.cout:,.2f} €".replace(",", " ").replace(".", ",") if self.cout else ""


def _header(entry: Entry) -> str:
    lines = [
        f"titre = {json.dumps(entry.titre, ensure_ascii=False)}",
        f"type = {json.dumps(entry.type, ensure_ascii=False)}",
        f"date = {json.dumps(entry.date)}",
    ]
    if entry.km is not None:
        lines.append(f"km = {int(entry.km)}")
    lines += [f"statut = {json.dumps(entry.statut, ensure_ascii=False)}", f"cout = {float(entry.cout)!r}"]
    return "+++\n" + "\n".join(lines) + "\n+++\n"


def entry_dir(vroot: Path, slug: str) -> Path | None:
    if not SLUG.match(slug):
        return None
    path = vroot / CARNET / slug
    return path if (path / "fiche.md").is_file() else None


def load(vroot: Path, slug: str) -> Entry | None:
    folder = entry_dir(vroot, slug)
    if folder is None:
        return None
    text = (folder / "fiche.md").read_text(encoding="utf-8", errors="replace")
    meta: dict = {}
    if text.startswith("+++\n") and "\n+++\n" in text[4:]:
        head, text = text[4:].split("\n+++\n", 1)
        try:
            meta = tomllib.loads(head)
        except tomllib.TOMLDecodeError:
            meta = {}
    return Entry(
        slug=slug,
        titre=str(meta.get("titre") or slug),
        type=str(meta.get("type") or "réparation"),
        date=str(meta.get("date") or slug[:10]),
        km=int(meta["km"]) if isinstance(meta.get("km"), int) else None,
        statut=str(meta.get("statut") or "ouverte"),
        cout=float(meta.get("cout") or 0.0),
        texte=text.lstrip("\n"),
    )


def entries(vroot: Path) -> list[Entry]:
    folder = vroot / CARNET
    if not folder.is_dir():
        return []
    found = [e for d in folder.iterdir() if d.is_dir() and (e := load(vroot, d.name))]
    return sorted(found, key=lambda e: (e.date, e.slug), reverse=True)


def save(vroot: Path, entry: Entry) -> None:
    write_atomic(vroot / CARNET / entry.slug / "fiche.md", _header(entry) + "\n" + entry.texte.replace("\r\n", "\n"))


def parse_fields(titre: str, type_: str, day: str, km: str, statut: str = "ouverte", cout: str = "") -> dict:
    titre = titre.strip()
    if not titre:
        raise WorkshopError("Il faut un titre.")
    try:
        Date.fromisoformat(day)
    except ValueError as exc:
        raise WorkshopError("Date attendue sous la forme AAAA-MM-JJ.") from exc
    km_value = int(re.sub(r"\s", "", km)) if re.sub(r"\s", "", km).isdigit() else None
    try:
        cost = float(cout.replace(" ", "").replace(",", ".")) if cout.strip() else 0.0
    except ValueError as exc:
        raise WorkshopError("Coût : un nombre, ex. 312,50.") from exc
    return {
        "titre": titre[:200],
        "type": type_ if type_ in TYPES else TYPES[0],
        "date": day,
        "km": km_value,
        "statut": statut if statut in STATUSES else STATUSES[0],
        "cout": cost,
    }


def create(vroot: Path, titre: str, type_: str, day: str, km: str) -> Entry:
    fields = parse_fields(titre, type_, day, km)
    base = f"{day}-{slugify(fields['titre'])}"
    slug, n = base, 2
    while (vroot / CARNET / slug).exists():
        slug, n = f"{base}-{n}", n + 1
    entry = Entry(slug=slug, **fields, texte="## Symptôme\n\n\n## Diagnostic\n\n\n## Réparation\n\n\n## Pièces\n\n")
    save(vroot, entry)
    return entry


def _free_name(folder: Path, stem: str, suffix: str) -> str:
    name, n = f"{stem}{suffix}", 2
    while (folder / name).exists():
        name, n = f"{stem}-{n}{suffix}", n + 1
    return name


def add_photo(vroot: Path, slug: str, filename: str, data: bytes) -> str:
    folder = entry_dir(vroot, slug)
    suffix = Path(filename).suffix.lower()
    if folder is None or suffix not in IMAGES or not data or len(data) > MAX_UPLOAD:
        raise WorkshopError("Photo refusée (png, jpg, gif, webp, heic ; 30 Mo au plus).")
    stem = slugify(Path(filename).stem, 40)
    name = _free_name(folder / "images", stem, suffix)
    write_atomic(folder / "images" / name, data)
    return f"![{Path(filename).stem}](images/{name})"


def insert_page(root: Path, vroot: Path, slug: str, item_id: str, link_only: bool = False) -> str:
    """Markdown for a page set aside: its image (copied into the record) and a link to the page, or the link alone."""
    folder = entry_dir(vroot, slug)
    item, image = basket_item(root, item_id), basket_image(root, item_id)
    if folder is None or item is None or image is None:
        raise WorkshopError("Page introuvable dans le panier.")
    if link_only:
        return f"[{item['titre']} p. {item['page']}]({reader.url(item['src'], item['page'], item['titre'])})"
    name = f"page-{item_id}.png"
    (folder / "images").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(image, folder / "images" / name)
    label = f"{item['titre']} p. {item['page']}"
    link = reader.url(item["src"], item["page"], item["titre"])
    return f"![{label}](images/{name})\n*Source : [{label}]({link})*"
