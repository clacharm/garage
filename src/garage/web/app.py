"""The garage site: pick a vehicle, search its documents and parts catalogue, read its PDFs in French and English."""

import html
import json
import posixpath
import re
import sqlite3
from datetime import date as Date
from pathlib import Path
from urllib.parse import quote, unquote, urlencode

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from starlette.exceptions import HTTPException as StarletteHTTPException

from garage import (
    __version__,
    assistant,
    books,
    carnet,
    config,
    creation,
    desktop_open,
    factures,
    indexing,
    library,
    markdown,
    ocr,
    reader,
    recherche,
    vehicles,
    workshop,
)
from garage.web.update_api import router as update_router

HERE = Path(__file__).parent
MEDIA = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}
SNIPPET_LIMIT = 60
EPC_LIMIT = 200
FICHE_SKIP = {"README.md"}
INDEX_LINKS = [
    ("ETAT_bibliotheque.md", "État de la bibliothèque"),
    ("_index/LIAISONS.md", "Liaisons composant → documents"),
    ("_index/INVENTAIRE.md", "Inventaire des PDF"),
    ("README.md", "README"),
]

app = FastAPI(title="Garage de Cédric", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.include_router(update_router)
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters["q"] = lambda s: quote(str(s), safe="")
templates.env.globals["version"] = __version__


def fmt_number(value, unit: str = "") -> str:
    """12345 -> « 12 345 km » (French grouping); empty stays empty."""
    if value is None or value == "":
        return ""
    text = f"{value:,.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else f"{value:,}"
    return text.replace(",", "\u202f").replace(".", ",") + (f" {unit}" if unit else "")


templates.env.filters["n"] = fmt_number
templates.env.filters["hl"] = lambda text, q: mark_words(str(text or ""), q)
templates.env.filters["lecteur"] = lambda src, page=None, title="": reader.url(src, page, title)
templates.env.globals["vehicle_pdf"] = reader.vehicle_pdf


class SetupNeeded(Exception):
    """The data folder is not set up on this machine."""


def wants_page(request: Request) -> bool:
    """A page asked by the window (an HTML error page with a way back), not an API call (JSON as before)."""
    return not request.url.path.startswith("/api") and "text/html" in request.headers.get("accept", "")


ERROR_TITLES = {404: "Introuvable", 415: "Ce fichier ne s'affiche pas ici", 422: "Adresse incomplète ou incorrecte"}


def error_page(request: Request, status: int, detail: str) -> HTMLResponse:
    title = ERROR_TITLES.get(status, "Erreur")
    response = templates.TemplateResponse(
        request, "error.html", {"version": __version__, "status": status, "title": title, "detail": detail}
    )
    response.status_code = status
    return response


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if wants_page(request):
        return error_page(request, exc.status_code, str(exc.detail))
    return await http_exception_handler(request, exc)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if wants_page(request):
        fields = ", ".join(str(e.get("loc", ["?"])[-1]) for e in exc.errors())
        return error_page(request, 422, f"Valeur non comprise pour : {fields}.")
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(SetupNeeded)
async def setup_needed(_: Request, __: SetupNeeded) -> RedirectResponse:
    return RedirectResponse("/reglages")


def garage_root() -> Path:
    root = config.data_dir()
    if root is None or not root.is_dir():
        raise SetupNeeded
    return root


def vehicle(veh: str, root: Path = Depends(garage_root)) -> tuple[str, Path]:
    vroot = vehicles.vehicle_root(root, veh)
    if vroot is None:
        raise HTTPException(404, "Véhicule inconnu")
    return veh, vroot


def page(request: Request, name: str, **context) -> HTMLResponse:
    if (veh := context.get("veh")) and (root := config.data_dir()):
        context.setdefault("veh_label", vehicles.label(root, veh))
    return templates.TemplateResponse(request, name, {"version": __version__, **context})


def md(text: str, veh: str, folder: str) -> str:
    """Markdown of a vehicle note as safe HTML, its references (RM616E p. 1081…) linked to the manual at that page."""
    root = config.data_dir()
    vroot = vehicles.vehicle_root(root, veh) if root else None
    return markdown.to_html(text, veh, folder, vehicles.references(vroot) if vroot else None)


def mark_words(text: str, query: str) -> Markup:
    """`text` escaped, the words of the query (without accents nor capitals) in <mark>."""
    terms = recherche.words(query)
    low = recherche.plain(text)
    if not terms or len(low) != len(text):
        return Markup(html.escape(text))  # noqa: S704
    spans = sorted((m.start(), m.end()) for t in terms for m in re.finditer(re.escape(t), low))
    out, at = [], 0
    for start, end in spans:
        if start < at:
            continue
        out += [html.escape(text[at:start]), "<mark>", html.escape(text[start:end]), "</mark>"]
        at = end
    out.append(html.escape(text[at:]))
    return Markup("".join(out))  # noqa: S704


def highlight(snippet: str) -> Markup:
    """An FTS5 snippet marked with \\x02 \\x03: the indexed text is escaped, only our own marks become HTML."""
    return Markup(html.escape(snippet).replace("\x02", "<mark>").replace("\x03", "</mark>"))  # noqa: S704


@app.get("/api/health")
def health() -> dict:
    root = config.data_dir()
    return {
        "ok": True,
        "version": __version__,
        "data_dir": str(root) if root else None,
        "vehicles": vehicles.vehicles(root) if root else [],
    }


@app.get("/", response_class=HTMLResponse)
def home(request: Request, root: Path = Depends(garage_root)):
    names = vehicles.vehicles(root)
    with carnet.connect(root) as con:
        cards = [
            {
                "name": v,
                "label": vehicles.label(root, v),
                **vehicles.counts(root / v),
                "carnet": carnet.summary(con, v),
            }
            for v in names
            if not vehicles.is_shared(v)
        ]
        notes = carnet.notes(con)
        alerts = [d for d in carnet.deadlines(con) if d["etat"] in ("dépassée", "bientôt")]
    shared = [
        {"name": v, "label": vehicles.label(root, v), **vehicles.counts(root / v)}
        for v in names
        if vehicles.is_shared(v)
    ]
    return page(request, "home.html", cards=cards, shared=shared, notes=notes, alerts=alerts, labels=labels(root))


def labels(root: Path) -> dict[str, str]:
    """The name shown for each vehicle (shared documentation left out)."""
    return {v: vehicles.label(root, v) for v in vehicles.vehicles(root) if not vehicles.is_shared(v)}


@app.get("/livres", response_class=HTMLResponse)
def book_page(
    request: Request,
    statut: str = "",
    priorite: str = "",
    q: str = "",
    rubrique: str = "",
    root: Path = Depends(garage_root),
):
    try:
        found, error = books.with_status(root), None
    except books.CatalogueError as exc:
        found, error = [], str(exc)
    wanted = books.words(q)
    shown = [
        b
        for b in found
        if (
            not statut
            or statut == "tous"
            or (statut == "present" and b.present)
            or (statut == "absent" and not b.present)
            or (statut == b.acces and not b.present)
        )
        and (not priorite or b.priorite == priorite)
        and (not rubrique or (b.rubrique or "Divers") == rubrique)
        and (not wanted or wanted <= books.words(" ".join([b.id, b.titre, *b.auteurs, b.editeur, b.rubrique])))
    ]
    by_rubrique: dict[str, list[books.Book]] = {}
    for book in shown:
        by_rubrique.setdefault(book.rubrique or "Divers", []).append(book)
    cards = [
        {"name": name, "count": len(items), "present": sum(b.present for b in items)}
        for name, items in by_rubrique.items()
        if not all(b.vehicules for b in items)  # books of one vehicle live under Constructeurs › make › vehicle
    ]
    return page(
        request,
        "livres.html",
        landing=not (statut or priorite or q or rubrique),
        cards=cards,
        by_rubrique=by_rubrique,
        total=len(found),
        present=sum(b.present for b in found),
        shown=len(shown),
        statut=statut,
        priorite=priorite,
        q=q,
        rubrique=rubrique,
        priorities=sorted({b.priorite for b in found if b.priorite}),
        error=error,
        catalogue=str(root / books.CATALOGUE),
        library=str(library.db_path() or ""),
    )


@app.get("/modeles", response_class=HTMLResponse)
def makes_page(request: Request, root: Path = Depends(garage_root)):
    found = library.makes()
    counts = {m.name.casefold(): m for m in found or []}
    mine: dict[str, library.Make] = {}
    for v in vehicles.owned(root):
        if v["marque"]:
            key = v["marque"].casefold()
            mine.setdefault(key, counts.get(key) or library.Make(v["marque"], 0))
    others = [m for m in found or [] if m.name.casefold() not in mine]
    return page(
        request,
        "modeles.html",
        favourites=list(mine.values()),
        makes=others,
        readable=found is not None,
        library=str(library.db_path() or ""),
    )


@app.get("/modeles/{marque}", response_class=HTMLResponse)
def make_page(request: Request, marque: str, root: Path = Depends(garage_root)):
    known = {m.name for m in library.makes() or []}
    mine = [v for v in vehicles.owned(root) if v["marque"].casefold() == marque.casefold()]
    if marque not in known and not mine:
        raise HTTPException(404, "Marque inconnue")
    manuals = library.manuals(marque) or [] if marque in known else []
    try:
        catalogue = books.with_status(root)
    except books.CatalogueError:
        catalogue = []
    blocks, used = [], set()
    for v in mine:
        keys = books.words(" ".join([v["modele"], *v["codes"]]))
        matching = [i for i, m in enumerate(manuals) if keys and keys & books.words(m["title"])]
        used.update(matching)
        blocks.append(
            {
                "vehicle": v,
                "books": [b for b in catalogue if v["folder"] in b.vehicules],
                "manuals": [manuals[i] for i in matching],
            }
        )
    others = [m for i, m in enumerate(manuals) if i not in used]
    return page(request, "modele.html", marque=marque, blocks=blocks, manuals=others, total=len(manuals))


@app.get("/bibliotheque/fichier/{file_id}")
def library_file(file_id: int):
    path = library.pdf_path(file_id)
    if path is None:
        raise HTTPException(404, "Fichier introuvable dans la Bibliothèque")
    return FileResponse(path, media_type=MEDIA[".pdf"], headers={"Content-Disposition": "inline"})


@app.get("/bibliotheque/fichier/{file_id}/section/{pos}")
def library_section(file_id: int, pos: int):
    data = library.section_bytes(file_id, pos)
    if data is None:
        raise HTTPException(404, "Section introuvable dans la Bibliothèque")
    return Response(data, media_type=MEDIA[".pdf"], headers={"Content-Disposition": "inline"})


@app.get("/reglages", response_class=HTMLResponse)
def settings(request: Request, error: str | None = None):
    root = config.data_dir()
    return page(
        request,
        "settings.html",
        current=str(root) if root else "",
        candidates=[str(c) for c in config.dropbox_candidates()],
        error=error,
        secrets=str(assistant.secrets_path()),
        has_key=bool(assistant.api_key()),
    )


@app.post("/reglages")
def save_settings(folder: str = Form(...)):
    path = Path(folder.strip()).expanduser()
    if not path.is_dir() or not vehicles.vehicles(path):
        message = "Ce dossier n'existe pas ou ne contient aucun véhicule (dossier avec un sous-dossier _index)."
        return RedirectResponse(f"/reglages?error={quote(message)}", status_code=303)
    config.save_data_dir(path)
    return RedirectResponse("/", status_code=303)


@app.get("/v/{veh}/", response_class=HTMLResponse)
def vehicle_home(request: Request, info: str = "", error: str = "", v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    identity = vroot / "_vehicule" / "01_Identite_vehicule.md"
    sheet = md(identity.read_text(encoding="utf-8", errors="replace"), veh, "_vehicule") if identity.is_file() else ""
    fiches = [
        {"title": f.stem.replace("_", " "), "rel": f.relative_to(vroot).as_posix()}
        for f in sorted((vroot / "_fiches").glob("*.md"))
        if not f.name.startswith("_") and f.name not in FICHE_SKIP
    ]
    links = [{"rel": rel, "label": label} for rel, label in INDEX_LINKS if (vroot / rel).is_file()]
    journal = workshop.entries(vroot)
    own_files = [
        {"rel": f.relative_to(vroot).as_posix(), "title": f.stem.replace("_", " ").lstrip("0123456789 ")}
        for f in sorted((vroot / "_vehicule").glob("*"))
        if f.suffix.lower() in EDITABLE_SUFFIXES and not f.name.startswith((".", "README"))
    ]
    return page(
        request,
        "vehicle.html",
        veh=veh,
        common=vehicles.is_shared(veh),
        doc_families=indexing.families(vroot),
        info=info,
        error=error,
        sheet=Markup(sheet),  # noqa: S704 - produced by markdown.to_html, which escapes everything
        fiches=fiches,
        links=links,
        counts=vehicles.counts(vroot),
        families=vehicles.families(vroot),
        has_groups=bool(vehicles.epc_groups(vroot)),
        journal=journal,
        open_entries=sum(e.statut == "ouverte" for e in journal),
        own_files=own_files,
        quick_open=[
            *sorted(vehicles.references(vroot)),
            *sorted({Path(d).name for d in vehicles.all_documents(vroot)}),
        ],
        q="",
        fam="",
        lang="",
    )


@app.get("/v/{veh}/search", response_class=HTMLResponse)
def search(
    request: Request,
    q: str = "",
    famille: str = "",
    langue: str = "",
    v: tuple[str, Path] = Depends(vehicle),
):
    veh, vroot = v
    q = q.strip()
    if not q:
        return RedirectResponse(f"/v/{quote(veh)}/")
    con = vehicles.connect(vroot)
    ctx = {
        "veh": veh,
        "q": q,
        "fam": famille,
        "lang": langue,
        "families": vehicles.families(vroot),
        "rows": [],
        "error": None,
        "carnet": {},
        "labels": {},
    }
    if not vehicles.is_shared(veh):
        with carnet.connect(vroot.parent) as book:
            ctx["carnet"] = recherche.search(book, q, veh, root=vroot.parent)
    if con is None:
        return page(request, "search.html", **ctx, built=False)
    sql = (
        "SELECT d.family, d.relpath, d.filename, f.page, d.lang,"
        " snippet(page_fts, 0, char(2), char(3), '…', 14) AS excerpt, bm25(page_fts) AS score"
        " FROM page_fts f JOIN document d ON d.id = f.doc_id WHERE page_fts MATCH ?"
    )
    params: list = [q]
    if famille:
        sql += " AND d.family = ?"
        params.append(famille)
    if langue:
        sql += " AND d.lang = ?"
        params.append(langue)
    sql += f" ORDER BY score LIMIT {SNIPPET_LIMIT}"
    with con:
        try:
            ctx["rows"] = [{**dict(r), "excerpt": highlight(r["excerpt"])} for r in con.execute(sql, params)]
        except sqlite3.Error as exc:
            safe = recherche.manual_query(q)  # « 1HD-FTE », « O'ring »: the words, quoted
            try:
                if not safe:
                    raise
                params[0] = safe
                ctx["rows"] = [{**dict(r), "excerpt": highlight(r["excerpt"])} for r in con.execute(sql, params)]
            except sqlite3.Error:
                ctx["error"] = str(exc)
    return page(request, "search.html", **ctx, built=True)


@app.get("/v/{veh}/epc", response_class=HTMLResponse)
def epc(request: Request, q: str = "", slug: str = "", browse: str = "", v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    groups = vehicles.epc_groups(vroot)
    ctx = {"veh": veh, "q": q.strip(), "has_groups": bool(groups), "mode": "form", "rows": [], "built": True}
    if slug:
        group = next((g for g in groups if g.get("slug") == slug), None)
        return page(request, "epc.html", **{**ctx, "mode": "group", "group": group})
    if browse:
        ordered = sorted(groups, key=lambda g: str(g.get("titre", "")).lower())
        return page(request, "epc.html", **{**ctx, "mode": "groups", "groups": ordered})
    if not ctx["q"]:
        return page(request, "epc.html", **ctx)
    con = vehicles.connect(vroot)
    if con is None:
        return page(request, "epc.html", **{**ctx, "mode": "search", "built": False})
    with con:
        try:
            rows = con.execute(
                "SELECT groupe, ref, libelle FROM epc_fts WHERE epc_fts MATCH ? LIMIT ?", [ctx["q"], EPC_LIMIT]
            )
            found = [dict(r) for r in rows]
        except sqlite3.Error:
            like = f"%{ctx['q']}%"
            rows = con.execute(
                "SELECT groupe, ref, libelle FROM epc WHERE ref LIKE ? OR libelle LIKE ? LIMIT ?",
                [like, like, EPC_LIMIT],
            )
            found = [dict(r) for r in rows]
    return page(request, "epc.html", **{**ctx, "mode": "search", "rows": found})


@app.get("/v/{veh}/browse", response_class=HTMLResponse)
def browse(request: Request, v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    return page(
        request,
        "browse.html",
        veh=veh,
        by_family=vehicles.pairs(vroot),
        facts=vehicles.facts(vroot),
        names=vehicles.FAMILY_NAMES,
        code_of=lambda name: ", ".join(dict.fromkeys(vehicles.REFERENCE.findall(name.upper()))),
    )


@app.get("/v/{veh}/ouvrir")
def open_document(doc: str = "", page: str = "", v: tuple[str, Path] = Depends(vehicle)):
    """Open a document of the vehicle by its reference (RM616E) or its name, at a page if given."""
    _, vroot = v
    wanted = doc.strip()
    rel = vehicles.references(vroot).get(wanted.upper())
    if rel is None and wanted:
        documents = vehicles.all_documents(vroot)
        low = wanted.lower()
        rel = next((d for d in documents if Path(d).name.lower() == low), None) or next(
            (d for d in documents if low in Path(d).name.lower()), None
        )
    if rel is None:
        raise HTTPException(404, f"Aucun document « {wanted} » dans ce véhicule")
    number = int(page) if page.strip().isdigit() else None
    return RedirectResponse(reader.url(reader.vehicle_pdf(v[0], rel), number), status_code=303)


@app.get("/v/{veh}/duo", response_class=HTMLResponse)
def duo(request: Request, en: str = "", fr: str = "", v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    sides = [
        {"label": label, "rel": rel if rel and vehicles.document_exists(vroot, rel) else None}
        for label, rel in (("EN", en), ("FR", fr))
    ]
    return page(request, "duo.html", veh=veh, sides=sides)


@app.get("/v/{veh}/file")
@app.get("/v/{veh}/pdf")
def file(request: Request, path: str = Query(""), v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    full = vehicles.safe_file(vroot, path)
    if full is None:
        section = vehicles.safe_section(vroot, path)
        if section is None:
            raise HTTPException(404, "Introuvable")
        return Response(
            vehicles.read_section(*section), media_type=MEDIA[".pdf"], headers={"Content-Disposition": "inline"}
        )
    suffix = full.suffix.lower()
    if suffix == ".md":
        folder = Path(path).parent.as_posix()
        body = md(full.read_text(encoding="utf-8", errors="replace"), veh, "" if folder == "." else folder)
        edit = path if editable(vroot, path) else None
        return page(request, "note.html", veh=veh, title=full.name, body=Markup(body), edit=edit)  # noqa: S704
    if suffix not in MEDIA:
        raise HTTPException(415, "Ce type de fichier ne s'affiche pas ici")
    return FileResponse(full, media_type=MEDIA[suffix], headers={"Content-Disposition": "inline"})


# ---------------------------------------------------------------- carnet


def kind_of(name: str) -> carnet.Kind:
    kind = carnet.KINDS.get(name)
    if kind is None or kind.name == "fiche":
        raise HTTPException(404, "Inconnu")
    return kind


def back_to(target: str, fallback: str) -> str:
    """Only a path of this site, never another site (`//host`)."""
    return target if target.startswith("/") and not target.startswith("//") else fallback


def carnet_vehicle(veh: str, root: Path = Depends(garage_root)) -> tuple[str, Path]:
    if vehicles.is_shared(veh) or vehicles.vehicle_root(root, veh) is None:
        raise HTTPException(404, "Véhicule inconnu")
    return veh, root


@app.get("/v/{veh}/carnet", response_class=HTMLResponse)
def carnet_page(request: Request, v: tuple[str, Path] = Depends(carnet_vehicle)):
    veh, root = v
    with carnet.connect(root) as con:
        lists = {k: carnet.records(con, carnet.KINDS[k], veh) for k in ("entretien", "releve", "piece", "materiel")}
        ctx = {
            "sheet": carnet.sheet(con, veh),
            "summary": carnet.summary(con, veh),
            "notes": carnet.notes(con, veh),
            "contacts": carnet.contacts_by_id(con),
            "deadlines": carnet.deadlines(con, veh),
            "costs": carnet.costs(con, veh),
            "part_lines": carnet.lines_by_entretien(con, veh),
        }
    here = f"/v/{quote(veh)}/carnet"
    return page(
        request, "carnet.html", veh=veh, here=here, label=vehicles.label(root, veh), kinds=carnet.KINDS, **lists, **ctx
    )


@app.get("/v/{veh}/fiche", response_class=HTMLResponse)
def sheet_form(request: Request, v: tuple[str, Path] = Depends(carnet_vehicle)):
    veh, root = v
    with carnet.connect(root) as con:
        values = carnet.sheet(con, veh)
    return page(
        request,
        "form.html",
        veh=veh,
        kind=carnet.KINDS["fiche"],
        values=values,
        action=f"/v/{quote(veh)}/fiche",
        back=f"/v/{quote(veh)}/carnet",
        error=None,
        contacts={},
        vehicle_labels={},
        record_id=None,
    )


@app.post("/v/{veh}/fiche")
async def sheet_save(request: Request, v: tuple[str, Path] = Depends(carnet_vehicle)):
    veh, root = v
    form = {k: str(val) for k, val in (await request.form()).items()}
    try:
        values = carnet.clean(carnet.KINDS["fiche"], form)
    except carnet.Invalid as exc:
        return page(
            request,
            "form.html",
            veh=veh,
            kind=carnet.KINDS["fiche"],
            values=form,
            action=f"/v/{quote(veh)}/fiche",
            back=f"/v/{quote(veh)}/carnet",
            error=str(exc),
            contacts={},
            vehicle_labels={},
            record_id=None,
        )
    with carnet.connect(root) as con:
        carnet.save_sheet(con, veh, values)
    return RedirectResponse(f"/v/{quote(veh)}/carnet", status_code=303)


def record_form(
    request: Request,
    root: Path,
    kind: carnet.Kind,
    values: dict,
    record_id: int | None,
    back: str,
    error: str | None = None,
    part_lines: list[dict] | None = None,
    covered: set[int] | None = None,
) -> HTMLResponse:
    veh = values.get("vehicule") if kind.per_vehicle else None
    extra: dict = {"names": carnet.DEADLINE_NAMES if kind.name == "echeance" else ()}
    with carnet.connect(root) as con:
        contacts = carnet.contacts_by_id(con)
        if kind.name == "entretien":
            if part_lines is None:
                part_lines = carnet.lines(con, record_id) if record_id else []
            extra["part_lines"] = [*part_lines, {}]  # one empty row; the form adds or removes rows
            extra["rules"] = carnet.records(con, carnet.KINDS["echeance"], veh)
            extra["covered"] = covered or set()
            facture_id = values.get("facture_id")
            if facture_id and str(facture_id).isdigit():
                extra["facture"] = factures.get(con, int(facture_id))
    return page(
        request,
        "form.html",
        veh=veh,
        kind=kind,
        values=values,
        record_id=record_id,
        back=back,
        error=error,
        action=f"/carnet/{kind.name}/enregistrer",
        contacts=contacts,
        vehicle_labels=labels(root),
        **extra,
    )


@app.get("/carnet/{kind_name}/nouveau", response_class=HTMLResponse)
def new_record(
    request: Request, kind_name: str, vehicule: str = "", retour: str = "", root: Path = Depends(garage_root)
):
    kind = kind_of(kind_name)
    if kind.per_vehicle and vehicule not in labels(root):
        raise HTTPException(404, "Véhicule inconnu")
    defaults = {"vehicule": vehicule or None}
    for f in kind.fields:
        if f.type == "select" and f.required:
            defaults[f.name] = "normale" if f.choices == carnet.PRIORITIES else f.choices[0]
        if f.type == "date" and f.required:
            defaults[f.name] = Date.today().isoformat()
        if f.name in request.query_params and f.type not in (
            "facture",
            "bool",
        ):  # prefill, e.g. a garage read on an invoice
            defaults[f.name] = request.query_params[f.name]
    part_lines = None
    facture_id = request.query_params.get("facture", "")
    if kind.name == "entretien" and facture_id.isdigit():
        with carnet.connect(root) as con:
            facture = factures.get(con, int(facture_id))
            if facture is None or facture["vehicule"] != vehicule:
                raise HTTPException(404, "Facture inconnue")
            values, part_lines = factures.maintenance_defaults(facture, carnet.contacts_by_id(con))
        defaults.update(values)
    fallback = f"/v/{quote(vehicule)}/carnet" if vehicule else ("/adresses" if kind.name == "contact" else "/")
    return record_form(request, root, kind, defaults, None, back_to(retour, fallback), part_lines=part_lines)


@app.get("/carnet/{kind_name}/{record_id}", response_class=HTMLResponse)
def edit_record(request: Request, kind_name: str, record_id: int, retour: str = "", root: Path = Depends(garage_root)):
    kind = kind_of(kind_name)
    with carnet.connect(root) as con:
        values = carnet.get(con, kind, record_id)
    if values is None:
        raise HTTPException(404, "Introuvable")
    veh = values.get("vehicule")
    fallback = f"/v/{quote(veh)}/carnet" if veh else ("/adresses" if kind.name == "contact" else "/")
    return record_form(request, root, kind, values, record_id, back_to(retour, fallback))


@app.post("/carnet/{kind_name}/enregistrer")
async def save_record(request: Request, kind_name: str, root: Path = Depends(garage_root)):
    kind = kind_of(kind_name)
    raw = await request.form()
    form = {k: str(val) for k, val in raw.items()}
    record_id = int(form["id"]) if form.get("id", "").isdigit() else None
    vehicule = form.get("vehicule") or None
    back = back_to(form.get("retour", ""), "/")
    if (kind.per_vehicle or kind.name == "note") and vehicule is not None and vehicule not in labels(root):
        raise HTTPException(404, "Véhicule inconnu")
    part_lines = [
        dict(zip(("ref", "libelle", "quantite", "prix"), row, strict=True))
        for row in zip(*(raw.getlist(f"ligne_{k}") for k in ("ref", "libelle", "quantite", "prix")), strict=False)
    ]
    covered = {int(x) for x in raw.getlist("couvre") if str(x).isdigit()}
    try:
        values = carnet.clean(kind, form)
        rows = carnet.clean_lines(part_lines) if kind.name == "entretien" else []
    except carnet.Invalid as exc:
        return record_form(request, root, kind, form, record_id, back, str(exc), part_lines, covered)
    with carnet.connect(root) as con:
        saved = carnet.save(con, kind, values, record_id, vehicule)
        if kind.name == "entretien":
            carnet.save_lines(con, saved, rows)
            carnet.mark_done(con, sorted(covered), vehicule, values["date"], values["km"])
            if values.get("facture_id"):
                factures.link(con, values["facture_id"], saved)
    return RedirectResponse(back, status_code=303)


@app.post("/carnet/{kind_name}/{record_id}/supprimer")
def delete_record(kind_name: str, record_id: int, retour: str = Form(""), root: Path = Depends(garage_root)):
    kind = kind_of(kind_name)
    with carnet.connect(root) as con:
        carnet.delete(con, kind, record_id)
    return RedirectResponse(back_to(retour, "/"), status_code=303)


@app.post("/carnet/note/{record_id}/basculer")
def toggle_note(record_id: int, retour: str = Form(""), root: Path = Depends(garage_root)):
    with carnet.connect(root) as con:
        carnet.toggle_note(con, record_id)
    return RedirectResponse(back_to(retour, "/"), status_code=303)


@app.get("/pense-bete", response_class=HTMLResponse)
def notes_page(request: Request, root: Path = Depends(garage_root)):
    with carnet.connect(root) as con:
        todo, done = carnet.notes(con), carnet.notes(con, done=True)
    return page(request, "notes.html", todo=todo, done=done, labels=labels(root))


@app.get("/adresses", response_class=HTMLResponse)
def addresses(request: Request, q: str = "", categorie: str = "", root: Path = Depends(garage_root)):
    with carnet.connect(root) as con:
        rows = carnet.search_contacts(con, q.strip(), categorie)
    return page(request, "adresses.html", rows=rows, q=q, categorie=categorie, categories=carnet.CONTACT_CATEGORIES)


# ---------------------------------------------------------------- invoices and quotes


def read_invoice(root: Path, veh: str, rel: str) -> int:
    """Read one file of the vehicle (text layer or OCR) and keep its text; the invoice id."""
    full = vehicles.safe_file(root / veh, rel)
    if full is None or not rel.startswith(factures.FOLDERS):
        raise HTTPException(404, "Fichier introuvable")
    text, how = ocr.read(full)
    with carnet.connect(root) as con:
        return factures.save_text(con, veh, rel, text, how)


@app.get("/v/{veh}/factures", response_class=HTMLResponse)
def invoices(request: Request, error: str = "", v: tuple[str, Path] = Depends(carnet_vehicle)):
    veh, root = v
    with carnet.connect(root) as con:
        known = factures.records(con, veh)
        work = {e["id"]: e for e in carnet.records(con, carnet.KINDS["entretien"], veh)}
    rows = []
    for rel in factures.files(root / veh):
        record = known.get(rel)
        found = factures.parse(record["texte"]) if record and record.get("texte") else None
        rows.append(
            {
                "chemin": rel,
                "nom": Path(rel).name,
                "record": record,
                "found": found,
                "entretien": work.get(record["entretien_id"]) if record else None,
            }
        )
    return page(
        request,
        "factures.html",
        veh=veh,
        label=vehicles.label(root, veh),
        rows=rows,
        error=error,
        missing=ocr.missing_tools(),
        install=ocr.INSTALL,
    )


@app.post("/v/{veh}/factures")
async def upload_invoice(fichier: UploadFile = File(...), v: tuple[str, Path] = Depends(carnet_vehicle)):
    veh, root = v
    data = await fichier.read()
    try:
        rel = factures.store(root / veh, fichier.filename or "facture", data)
        facture_id = read_invoice(root, veh, rel)
    except ocr.Unreadable as exc:
        return RedirectResponse(f"/v/{quote(veh)}/factures?error={quote(str(exc))}", status_code=303)
    return RedirectResponse(f"/v/{quote(veh)}/factures/{facture_id}", status_code=303)


@app.post("/v/{veh}/factures/lire")
def read_existing_invoice(chemin: str = Form(...), v: tuple[str, Path] = Depends(carnet_vehicle)):
    veh, root = v
    try:
        facture_id = read_invoice(root, veh, chemin)
    except ocr.Unreadable as exc:
        return RedirectResponse(f"/v/{quote(veh)}/factures?error={quote(str(exc))}", status_code=303)
    return RedirectResponse(f"/v/{quote(veh)}/factures/{facture_id}", status_code=303)


@app.get("/v/{veh}/factures/{facture_id}", response_class=HTMLResponse)
def invoice(request: Request, facture_id: int, v: tuple[str, Path] = Depends(carnet_vehicle)):
    veh, root = v
    with carnet.connect(root) as con:
        record = factures.get(con, facture_id)
        if record is None or record["vehicule"] != veh:
            raise HTTPException(404, "Facture inconnue")
        contacts = carnet.contacts_by_id(con)
        sheet = carnet.sheet(con, veh)
        work = carnet.get(con, carnet.KINDS["entretien"], record["entretien_id"]) if record["entretien_id"] else None
    found = factures.parse(record["texte"] or "")
    contact_id = factures.match_contact(found["garage"], contacts)
    garage = {k: v for k, v in found["garage"].items() if v}
    back = f"/v/{quote(veh)}/factures/{facture_id}"
    new_contact = f"/carnet/contact/nouveau?{urlencode({'categorie': 'garage', **garage, 'retour': back})}"
    full = vehicles.safe_file(root / veh, record["chemin"])
    pages = ocr.page_count(full) if full and full.suffix.lower() == ".pdf" else 0
    return page(
        request,
        "facture.html",
        pages=pages,
        veh=veh,
        record=record,
        found=found,
        contact=contacts.get(contact_id),
        new_contact=new_contact,
        sheet=sheet,
        entretien=work,
        suffix=Path(record["chemin"]).suffix.lower(),
    )


@app.get("/v/{veh}/factures/{facture_id}/page/{number}.png")
def invoice_page(facture_id: int, number: int, v: tuple[str, Path] = Depends(carnet_vehicle)):
    veh, root = v
    with carnet.connect(root) as con:
        record = factures.get(con, facture_id)
    full = vehicles.safe_file(root / veh, record["chemin"]) if record and record["vehicule"] == veh else None
    if full is None or full.suffix.lower() != ".pdf" or not 1 <= number <= ocr.MAX_PAGES:
        raise HTTPException(404, "Introuvable")
    try:
        return Response(ocr.page_png(full, number), media_type="image/png")
    except ocr.Unreadable as exc:
        raise HTTPException(404, str(exc)) from None


# ---------------------------------------------------------------- search everywhere


@app.get("/recherche", response_class=HTMLResponse)
def search_all(request: Request, q: str = "", root: Path = Depends(garage_root)):
    q = q.strip()
    found, manuals = {}, []
    if q:
        with carnet.connect(root) as con:
            found = recherche.search(con, q, root=root)
        safe = recherche.manual_query(q)
        for veh in vehicles.vehicles(root):
            con = vehicles.connect(root / veh)
            if con is None or not safe:
                continue
            with con:
                try:
                    rows = con.execute(
                        "SELECT d.relpath, d.filename, f.page,"
                        " snippet(page_fts, 0, char(2), char(3), '…', 12) AS excerpt"
                        " FROM page_fts f JOIN document d ON d.id = f.doc_id WHERE page_fts MATCH ?"
                        " ORDER BY bm25(page_fts) LIMIT 5",
                        [safe],
                    ).fetchall()
                    total = con.execute("SELECT COUNT(*) FROM page_fts WHERE page_fts MATCH ?", [safe]).fetchone()[0]
                except sqlite3.Error:
                    continue
            if rows:
                hits = [{**dict(r), "excerpt": highlight(r["excerpt"])} for r in rows]
                manuals.append({"veh": veh, "label": vehicles.label(root, veh), "rows": hits, "total": total})
    return page(
        request,
        "recherche.html",
        q=q,
        found=found,
        manuals=manuals,
        labels=labels(root),
        kinds=carnet.KINDS,
        total=sum(len(v) for v in found.values()),
    )


@app.post("/v/{veh}/documents")
async def add_document(
    fichier: UploadFile = File(...),
    famille: str = Form(...),
    francais: str = Form(""),
    v: tuple[str, Path] = Depends(vehicle),
):
    veh, vroot = v
    data = await fichier.read()
    try:
        rel = indexing.store(vroot, famille, fichier.filename or "document.pdf", data, french=bool(francais))
        done = indexing.index(vroot, rel)
    except ocr.Unreadable as exc:
        return RedirectResponse(f"/v/{quote(veh)}/?error={quote(str(exc))}", status_code=303)
    s = "s" if done["pages"] > 1 else ""
    if done["searchable"]:
        message = f"{rel} ajouté : {done['pages']} page{s} indexée{s} ({done['lang']})."
    else:
        message = (
            f"{rel} ajouté ({done['pages']} page{s}), mais sans texte (scan) : il n'apparaîtra pas dans la recherche."
        )
    return RedirectResponse(f"/v/{quote(veh)}/?info={quote(message)}", status_code=303)


# ---------------------------------------------------------------- new vehicle

VEHICLE_FIELDS = (
    "dossier",
    "nom",
    "marque",
    "modele",
    "immatriculation",
    "vin",
    "annee",
    "moteur",
    "achat_date",
    "achat_km",
)


@app.get("/vehicules/nouveau", response_class=HTMLResponse)
def new_vehicle_form(request: Request, root: Path = Depends(garage_root)):
    return page(request, "vehicule_nouveau.html", values={}, error=None)


@app.post("/vehicules/nouveau")
async def new_vehicle(request: Request, root: Path = Depends(garage_root)):
    form = {k: str((await request.form()).get(k) or "").strip() for k in VEHICLE_FIELDS}
    folder, name = form["dossier"], form["nom"] or form["dossier"]
    try:
        sheet = carnet.clean(
            carnet.KINDS["fiche"],
            {
                "immatriculation": form["immatriculation"],
                "vin": form["vin"].upper(),
                "achat_date": form["achat_date"],
                "achat_km": form["achat_km"],
            },
        )
        achat = " / ".join(x for x in (sheet["achat_date"], fmt_number(sheet["achat_km"], "km")) if x)
        creation.build(
            root,
            folder,
            name,
            {
                "marque": form["marque"],
                "modele": form["modele"],
                "vin": sheet["vin"],
                "immatriculation": sheet["immatriculation"],
                "annee": form["annee"],
                "moteur": form["moteur"],
                "achat_date": sheet["achat_date"],
                "achat": achat,
            },
        )
    except (creation.Refused, carnet.Invalid) as exc:
        response = page(request, "vehicule_nouveau.html", values=form, error=str(exc))
        response.status_code = 400
        return response
    with carnet.connect(root) as con:
        carnet.save_sheet(con, folder, sheet)
    message = f"{name} est créé. Ajoute ses documents ci-dessous, et son carnet est prêt."
    return RedirectResponse(f"/v/{quote(folder)}/?info={quote(message)}", status_code=303)


# ------------------------------------------------------------------------------------------------ reader and basket


@app.get("/lecteur", response_class=HTMLResponse)
def reader_page(request: Request, src: str = "", page: str = "", titre: str = "", embed: str = ""):
    if not reader.valid(src):
        raise HTTPException(404, "Document inconnu")
    root = config.data_dir()
    title = titre or Path(unquote(src.split("?path=")[-1])).name or "Document"
    return templates.TemplateResponse(
        request,
        "lecteur.html",
        {
            # a form sends page="" when no page is typed: open at the first page
            "cfg": {"src": src, "page": max(1, int(page)) if page.strip().isdigit() else 1, "titre": title},
            "embed": embed.strip() not in ("", "0"),
            "basket": len(workshop.basket_items(root)) if root else 0,
        },
    )


@app.post("/api/ouvrir-systeme")
def open_in_system_viewer(src: str = Form("")):
    """The document shown in the reader, opened in Preview (macOS) or the default viewer (Linux)."""
    path = desktop_open.open_in_system(src)
    if path is None:
        raise HTTPException(404, "Document introuvable")
    return {"opened": path.name}


@app.post("/api/panier")
async def basket_add(
    src: str = Form(""),
    page: int = Form(1),
    titre: str = Form(""),
    image: UploadFile = File(...),
    root: Path = Depends(garage_root),
):
    try:
        item = workshop.add_to_basket(root, src, page, titre, await image.read())
    except workshop.WorkshopError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"item": item, "count": len(workshop.basket_items(root))}


@app.get("/panier", response_class=HTMLResponse)
def basket_page(request: Request, root: Path = Depends(garage_root)):
    items = [{**i, "lien": reader.url(i["src"], i["page"], i["titre"])} for i in reversed(workshop.basket_items(root))]
    return page(request, "panier.html", items=items)


@app.get("/panier/{item_id}.png")
def basket_png(item_id: str, root: Path = Depends(garage_root)):
    path = workshop.basket_image(root, item_id)
    if path is None:
        raise HTTPException(404, "Page introuvable")
    return FileResponse(path, media_type="image/png")


@app.post("/panier/{item_id}/supprimer")
def basket_remove(item_id: str, root: Path = Depends(garage_root)):
    workshop.remove_from_basket(root, item_id)
    return RedirectResponse("/panier", status_code=303)


@app.post("/api/apercu", response_class=HTMLResponse)
def preview(veh: str = Form(""), dossier: str = Form(""), texte: str = Form("")):
    return HTMLResponse(md(texte, veh, dossier))


# ------------------------------------------------------------------------------------------------ journal de bord
# The log book: Markdown records in <vehicle>/_vehicule/carnet/ (workshop.CARNET), apart from the SQLite carnet above.


def entry_or_404(vroot: Path, slug: str) -> workshop.Entry:
    entry = workshop.load(vroot, slug)
    if entry is None:
        raise HTTPException(404, "Fiche introuvable")
    return entry


@app.get("/v/{veh}/journal", response_class=HTMLResponse)
def log_book(request: Request, type: str = "", statut: str = "", v: tuple[str, Path] = Depends(vehicle)):  # noqa: A002
    veh, vroot = v
    found = [e for e in workshop.entries(vroot) if (not type or e.type == type) and (not statut or e.statut == statut)]
    return page(
        request,
        "journal.html",
        veh=veh,
        entries=found,
        types=workshop.TYPES,
        statuses=workshop.STATUSES,
        ftype=type,
        fstatut=statut,
        today=Date.today().isoformat(),
        error=None,
    )


@app.post("/v/{veh}/journal")
def log_book_new(
    request: Request,
    titre: str = Form(""),
    type: str = Form(""),
    date: str = Form(""),
    km: str = Form(""),  # noqa: A002
    v: tuple[str, Path] = Depends(vehicle),
):
    veh, vroot = v
    try:
        entry = workshop.create(vroot, titre, type, date, km)
    except workshop.WorkshopError as exc:
        response = page(
            request,
            "journal.html",
            veh=veh,
            entries=workshop.entries(vroot),
            types=workshop.TYPES,
            statuses=workshop.STATUSES,
            ftype="",
            fstatut="",
            today=Date.today().isoformat(),
            error=str(exc),
        )
        response.status_code = 400
        return response
    return RedirectResponse(f"/v/{quote(veh)}/journal/{entry.slug}/modifier", status_code=303)


@app.get("/v/{veh}/journal/{slug}", response_class=HTMLResponse)
def log_entry(request: Request, slug: str, v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    entry = entry_or_404(vroot, slug)
    body = Markup(md(entry.texte, veh, entry.folder))  # noqa: S704 - escaped by markdown.to_html
    return page(request, "journal_fiche.html", veh=veh, e=entry, body=body)


@app.get("/v/{veh}/journal/{slug}/modifier", response_class=HTMLResponse)
def log_entry_edit(request: Request, slug: str, v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    entry = entry_or_404(vroot, slug)
    root = vroot.parent
    return page(
        request,
        "journal_modifier.html",
        veh=veh,
        e=entry,
        types=workshop.TYPES,
        statuses=workshop.STATUSES,
        preview=Markup(md(entry.texte, veh, entry.folder)),  # noqa: S704
        basket=list(reversed(workshop.basket_items(root))),
        error=None,
    )


@app.post("/v/{veh}/journal/{slug}")
def log_entry_save(
    request: Request,
    slug: str,
    titre: str = Form(""),
    type: str = Form(""),
    date: str = Form(""),  # noqa: A002
    km: str = Form(""),
    statut: str = Form(""),
    cout: str = Form(""),
    texte: str = Form(""),
    v: tuple[str, Path] = Depends(vehicle),
):
    veh, vroot = v
    entry = entry_or_404(vroot, slug)
    try:
        fields = workshop.parse_fields(titre, type, date, km, statut, cout)
    except workshop.WorkshopError as exc:
        entry.texte = texte
        response = page(
            request,
            "journal_modifier.html",
            veh=veh,
            e=entry,
            types=workshop.TYPES,
            statuses=workshop.STATUSES,
            preview=Markup(md(texte, veh, entry.folder)),  # noqa: S704
            basket=list(reversed(workshop.basket_items(vroot.parent))),
            error=str(exc),
        )
        response.status_code = 400
        return response
    workshop.save(vroot, workshop.Entry(slug=slug, **fields, texte=texte))
    return RedirectResponse(f"/v/{quote(veh)}/journal/{slug}", status_code=303)


@app.post("/v/{veh}/journal/{slug}/photo")
async def log_entry_photo(slug: str, photo: UploadFile = File(...), v: tuple[str, Path] = Depends(vehicle)):
    _, vroot = v
    entry_or_404(vroot, slug)
    try:
        return {"markdown": workshop.add_photo(vroot, slug, photo.filename or "photo.jpg", await photo.read())}
    except workshop.WorkshopError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/v/{veh}/journal/{slug}/panier/{item_id}")
def log_entry_insert(slug: str, item_id: str, mode: str = "", v: tuple[str, Path] = Depends(vehicle)):
    _, vroot = v
    entry_or_404(vroot, slug)
    try:
        return {"markdown": workshop.insert_page(vroot.parent, vroot, slug, item_id, link_only=mode == "lien")}
    except workshop.WorkshopError as exc:
        raise HTTPException(404, str(exc)) from exc


# ------------------------------------------------------------------------------------------------ my vehicles' data

FIELDS = [
    ("nom", "Nom affiché", "str", "Toyota Land Cruiser HDJ100"),
    ("marque", "Marque", "str", "Toyota"),
    ("modele", "Modèle", "str", "Land Cruiser 100"),
    ("codes", "Codes (châssis, type), séparés par des virgules", "list", "HDJ100"),
    ("annee", "Année", "int", "2002"),
    ("motorisation", "Motorisation", "str", "1HD-FTE"),
    ("boite", "Boîte de vitesses", "str", "BVA 4 rapports A442F"),
    ("vin", "VIN", "str", ""),
    ("immatriculation", "Immatriculation", "str", ""),
    ("date_achat", "Date d'achat", "str", "AAAA-MM-JJ"),
    ("km", "Kilométrage actuel", "int", ""),
    ("notes", "Notes", "str", ""),
]
EDITABLE_DIRS = ("_vehicule/", "_fiches/")
EDITABLE_SUFFIXES = (".md", ".csv")


def toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(json.dumps(str(v), ensure_ascii=False) for v in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)


@app.get("/v/{veh}/donnees", response_class=HTMLResponse)
def vehicle_data(request: Request, v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    data = vehicles.info(vroot)
    fields = [
        {
            "name": name,
            "label": label,
            "kind": kind,
            "hint": hint,
            "value": ", ".join(data.get(name, [])) if kind == "list" else data.get(name, ""),
        }
        for name, label, kind, hint in FIELDS
    ]
    return page(request, "donnees.html", veh=veh, fields=fields, possede=data.get("possede", True))


@app.post("/v/{veh}/donnees")
async def vehicle_data_save(request: Request, v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    form = await request.form()
    data = vehicles.info(vroot)
    for name, _, kind, _ in FIELDS:
        raw = str(form.get(name, "")).strip()
        if not raw:
            data.pop(name, None)
        elif kind == "int":
            digits = re.sub(r"\s", "", raw)
            if digits.isdigit():
                data[name] = int(digits)
        elif kind == "list":
            data[name] = [c.strip() for c in raw.split(",") if c.strip()]
        else:
            data[name] = raw[:500]
    # the form always sends _possede_box with the checkbox, so an unticked box is known; elsewhere, keep the value
    data["possede"] = "possede" in form if "_possede_box" in form else data.get("possede", True)
    body = "# Véhicule du garage\n" + "".join(f"{k} = {toml_value(v)}\n" for k, v in data.items())
    workshop.write_atomic(vroot / "vehicule.toml", body)
    return RedirectResponse(f"/v/{quote(veh)}/", status_code=303)


def editable(vroot: Path, rel: str) -> Path | None:
    norm = posixpath.normpath(rel or "")
    if norm.startswith("..") or not norm.startswith(EDITABLE_DIRS) or not norm.lower().endswith(EDITABLE_SUFFIXES):
        return None
    return vehicles.safe_file(vroot, norm)


@app.get("/v/{veh}/modifier", response_class=HTMLResponse)
def edit_note(request: Request, path: str = "", v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    full = editable(vroot, path)
    if full is None:
        raise HTTPException(404, "Ce fichier ne se modifie pas ici")
    rel = full.relative_to(vroot.resolve()).as_posix()
    text = full.read_text(encoding="utf-8", errors="replace")
    folder = posixpath.dirname(rel)
    is_csv = rel.lower().endswith(".csv")
    return page(
        request,
        "modifier.html",
        veh=veh,
        rel=rel,
        text=text,
        csv=is_csv,
        folder=folder,
        preview=Markup("" if is_csv else md(text, veh, folder)),  # noqa: S704
    )


@app.post("/v/{veh}/modifier")
def edit_note_save(path: str = Form(""), texte: str = Form(""), v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    full = editable(vroot, path)
    if full is None:
        raise HTTPException(404, "Ce fichier ne se modifie pas ici")
    workshop.write_atomic(full, texte.replace("\r\n", "\n"))
    rel = full.relative_to(vroot.resolve()).as_posix()
    target = f"/v/{quote(veh)}/file?path={quote(rel)}" if rel.endswith(".md") else f"/v/{quote(veh)}/"
    return RedirectResponse(target, status_code=303)


# ------------------------------------------------------------------------------------------------ repair assistant


def parse_ceiling(value: str) -> float:
    try:
        return float(value.replace(",", "."))
    except ValueError:
        return 0.0


def thread(veh: str, entry: workshop.Entry, conversation: dict | None) -> list[dict]:
    """The turns of the kept exchange, answers rendered, each answer with the question it replied to."""
    if not conversation:
        return []
    shown, last_question = [], ""
    for turn in conversation["turns"]:
        if turn["role"] == "user":
            last_question = turn["text"]
            shown.append({**turn})
        else:
            html_text = Markup(md(turn["text"], veh, entry.folder))  # noqa: S704 - escaped
            shown.append({**turn, "html": html_text, "question": last_question})
    return shown


def assistant_page(request: Request, veh: str, vroot: Path, entry: workshop.Entry, **extra) -> HTMLResponse:
    images = assistant.record_images(vroot, entry)
    conversation = assistant.load_conversation(vroot, entry.slug, entry)
    chars = len(assistant.prompt_text(vehicles.info(vroot), entry, ""))
    if conversation:
        chars += assistant.conversation_chars(conversation)
    sent_images = len(conversation.get("images", [])) if conversation else len(images)
    estimates = {alias: assistant.estimate(alias, chars, sent_images) for alias in assistant.MODELS}
    context = {
        "veh": veh,
        "e": entry,
        "images": images,
        "models": assistant.MODELS,
        "estimates": estimates,
        "image_tokens": assistant.IMAGE_TOKENS,
        "chars": chars,
        "sent_images": sent_images,
        "has_key": bool(assistant.api_key()),
        "console": assistant.CONSOLE,
        "pricing": assistant.PRICING,
        "default": assistant.DEFAULT_MODEL,
        "conversation": conversation,
        "thread": thread(veh, entry, conversation),
        "conv_model": assistant.MODELS.get((conversation or {}).get("model", ""), None),
        "error": None,
        "question": "",
        "message": "",
        "chosen": [],
        "modele": (conversation or {}).get("model", assistant.DEFAULT_MODEL),
    }
    return page(request, "assistant.html", **{**context, **extra})


def failed(response: HTMLResponse, status: int) -> HTMLResponse:
    response.status_code = status
    return response


@app.get("/v/{veh}/journal/{slug}/assistant", response_class=HTMLResponse)
def assistant_form(request: Request, slug: str, v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    return assistant_page(request, veh, vroot, entry_or_404(vroot, slug))


@app.post("/v/{veh}/journal/{slug}/assistant", response_class=HTMLResponse)
def assistant_ask(
    request: Request,
    slug: str,
    modele: str = Form(assistant.DEFAULT_MODEL),
    question: str = Form(""),
    images: list[str] = Form([]),
    plafond: str = Form("0"),
    v: tuple[str, Path] = Depends(vehicle),
):
    """The first question: it opens a new exchange, kept with the record."""
    veh, vroot = v
    entry = entry_or_404(vroot, slug)
    allowed = set(assistant.record_images(vroot, entry))
    chosen = [i for i in images if i in allowed]
    paths = [vroot / workshop.CARNET / slug / i for i in chosen]
    chars = len(assistant.prompt_text(vehicles.info(vroot), entry, question))
    cost = assistant.estimate(modele, chars, len(paths))
    keep = {"question": question, "chosen": chosen, "modele": modele}
    if parse_ceiling(plafond) < cost.usd:
        error = f"Estimation {cost.label} au-dessus du plafond confirmé : relever le plafond."
        return failed(assistant_page(request, veh, vroot, entry, error=error, **keep), 400)
    try:
        answer = assistant.ask(modele, vehicles.info(vroot), entry, question, paths)
    except assistant.AssistantError as exc:
        return failed(assistant_page(request, veh, vroot, entry, error=str(exc), **keep), 502)
    conversation = {
        "model": modele if modele in assistant.MODELS else assistant.DEFAULT_MODEL,
        "images": chosen,
        "turns": [],
    }
    assistant.record_turns(conversation, question or "Que me conseilles-tu pour cette intervention ?", answer)
    assistant.save_conversation(vroot, slug, conversation)
    return assistant_page(request, veh, vroot, entry)


@app.post("/v/{veh}/journal/{slug}/assistant/suite", response_class=HTMLResponse)
def assistant_follow_up(
    request: Request,
    slug: str,
    message: str = Form(""),
    plafond: str = Form("0"),
    v: tuple[str, Path] = Depends(vehicle),
):
    """A reply in the kept exchange: the whole conversation goes again (cached), to the same model."""
    veh, vroot = v
    entry = entry_or_404(vroot, slug)
    conversation = assistant.load_conversation(vroot, slug, entry)
    if conversation is None:
        error = "Aucune conversation en cours : poser d'abord une question."
        return failed(assistant_page(request, veh, vroot, entry, error=error), 400)
    if not message.strip():
        return failed(assistant_page(request, veh, vroot, entry, error="Message vide."), 400)
    allowed = set(assistant.record_images(vroot, entry))
    paths = [vroot / workshop.CARNET / slug / i for i in conversation.get("images", []) if i in allowed]
    from_record = bool(conversation.get("from_record"))
    chars = len(assistant.prompt_text(vehicles.info(vroot), entry, "", from_record)) + assistant.conversation_chars(
        conversation
    )
    cost = assistant.estimate(conversation["model"], chars + len(message), len(paths))
    if parse_ceiling(plafond) < cost.usd:
        error = f"Estimation {cost.label} au-dessus du plafond confirmé : relever le plafond."
        return failed(assistant_page(request, veh, vroot, entry, error=error, message=message), 400)
    history = [{"role": t["role"], "text": t["text"]} for t in conversation["turns"]]
    try:
        answer = assistant.ask(
            conversation["model"],
            vehicles.info(vroot),
            entry,
            message,
            paths,
            history=history,
            without_advice=from_record,
        )
    except assistant.AssistantError as exc:
        return failed(assistant_page(request, veh, vroot, entry, error=str(exc), message=message), 502)
    assistant.record_turns(conversation, message, answer)
    assistant.save_conversation(vroot, slug, conversation)
    return assistant_page(request, veh, vroot, entry)


@app.post("/v/{veh}/journal/{slug}/assistant/nouvelle")
def assistant_new(slug: str, v: tuple[str, Path] = Depends(vehicle)):
    veh, vroot = v
    entry_or_404(vroot, slug)
    assistant.clear_conversation(vroot, slug)
    return RedirectResponse(f"/v/{quote(veh)}/journal/{slug}/assistant", status_code=303)


@app.post("/v/{veh}/journal/{slug}/assistant/enregistrer")
def assistant_save(
    slug: str,
    reponse: str = Form(""),
    question: str = Form(""),
    modele: str = Form(""),
    cout: str = Form("0"),
    v: tuple[str, Path] = Depends(vehicle),
):
    veh, vroot = v
    entry = entry_or_404(vroot, slug)
    if reponse.strip():
        assistant.save_answer(vroot, entry, reponse, modele, parse_ceiling(cout), question)
    return RedirectResponse(f"/v/{quote(veh)}/journal/{slug}", status_code=303)


@app.post("/reglages/cle")
def save_api_key(cle: str = Form("")):
    if cle.strip():
        assistant.save_key(cle)
    return RedirectResponse("/reglages", status_code=303)
