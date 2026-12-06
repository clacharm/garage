#!/usr/bin/env python3
"""Turn a Markdown book list (the "Codex" list) into the catalogue of the Garage book page.

Reads the tables whose first column is `ID` (AUTO-001, TOY-001…), the section titles (`## 3. Mécanique…` → rubrique)
and the notes that follow a table or a `#### AUTO-008 — …` block: Éditeur, Langue, Format, ISBN, links. The catalogue
is then edited by hand (it is never overwritten): `trouve = ["…"]` or `absent = true` to correct the automatic status.

Usage: uv run python outils/livres.py <liste.md> <Garage_Cedric>/_livres/catalogue.toml
"""

import argparse
import json
import re
import sys
from pathlib import Path

ID = re.compile(r"^(?:AUTO|TOY)-\d+$")
DETAIL = re.compile(r"^#{3,4}\s+((?:AUTO|TOY)-\d+)\b")
HEADING = re.compile(r"^(#{2,4})\s+(.*)$")
SECTION = re.compile(r"^\d+\.\s*")
URL = re.compile(r"https?://\S+")
ISBN = re.compile(r"\b97[89]\d{10}\b")
ISBN_LINE = re.compile(r"^-\s*((?:AUTO|TOY)-\d+)\s*:\s*(97[89]\d{10})\b")
FACT = re.compile(r"^(?P<key>[^:|#]{2,60}?)\s*:\s*(?P<value>.*?)\.?\s*$")
UNKNOWN = {"", "nc", "à confirmer", "a confirmer"}
LANGS = {"anglais": "EN", "français": "FR", "francais": "FR", "allemand": "DE"}
COLUMNS = {
    "titre": "titre",
    "désignation": "titre",
    "auteurs": "auteurs",
    "auteur": "auteurs",
    "auteur ou organisme": "auteurs",
    "auteur principal": "auteurs",
    "éditeur": "editeur",
    "édition": "edition",
    "année": "edition",
    "langue": "langue",
    "niveau": "niveau",
    "priorité": "priorite",
    "statut": "statut_codex",
    "référence": "reference",
}
ORDER = [
    "id",
    "rubrique",
    "titre",
    "auteurs",
    "editeur",
    "edition",
    "langue",
    "niveau",
    "priorite",
    "statut_codex",
    "acces",
    "format",
    "isbn",
    "vehicules",
    "note",
    "liens",
]


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def lang(value: str) -> str:
    value = value.strip().rstrip(".")
    return LANGS.get(value.lower(), value.upper() if len(value) <= 3 else value)


def authors(value: str) -> list[str]:
    if value.lower() in UNKNOWN:
        return []
    return [a.strip() for a in value.split(",") if a.strip()]


class Parser:
    def __init__(self) -> None:
        self.books: dict[str, dict] = {}
        self.rubrique = ""
        self.vehicles: list[str] = []
        self.table_ids: list[str] = []  # books of the last table: the notes after it are theirs
        self.detail: str | None = None  # inside a `#### AUTO-008 — …` block
        self.pending_label: str | None = None  # "PDF éditeur :" waiting for its URL on the next line

    def targets(self) -> list[dict]:
        ids = [self.detail] if self.detail else self.table_ids
        return [self.books[i] for i in ids if i in self.books]

    def heading(self, level: int, text: str) -> None:
        self.pending_label = None
        if match := DETAIL.match("#" * level + " " + text):
            self.detail = match[1]
            return
        self.detail = None
        if level == 2:
            self.rubrique = SECTION.sub("", text).strip()
            self.vehicles = ["HDJ100"] if "HDJ100" in text else []
            self.table_ids = []

    def table(self, header: list[str], rows: list[list[str]]) -> None:
        names = [COLUMNS.get(h.lower()) for h in header]
        self.table_ids = []
        for row in rows:
            if not row or not ID.match(row[0]):
                continue
            book = self.books.setdefault(row[0], {"id": row[0], "rubrique": self.rubrique, "liens": [], "isbn": []})
            for name, value in zip(names[1:], row[1:], strict=False):
                if not name or value.lower() in UNKNOWN:
                    continue
                if name == "auteurs":
                    book["auteurs"] = authors(value)
                elif name == "langue":
                    book["langue"] = lang(value)
                else:
                    book[name] = value
            if ref := book.pop("reference", None):
                book["titre"] = (
                    f"{book.get('titre', ref)} ({ref})" if ref not in book.get("titre", "") else book["titre"]
                )
            if self.vehicles:
                book["vehicules"] = list(self.vehicles)
            self.table_ids.append(row[0])
        self.detail = None

    def add_link(self, label: str, url: str) -> None:
        for book in self.targets():
            link = {"label": label, "url": url.rstrip(".,)")}
            if link not in book["liens"]:
                book["liens"].append(link)

    def text(self, line: str) -> None:
        if match := ISBN_LINE.match(line):
            if match[1] in self.books and match[2] not in self.books[match[1]]["isbn"]:
                self.books[match[1]]["isbn"].append(match[2])
            return
        if (url := URL.fullmatch(line)) and self.pending_label:
            self.add_link(self.pending_label, url[0])
            return
        self.pending_label = None
        if line.endswith(":") and not URL.search(line):
            self.pending_label = line[:-1].strip()
            return
        fact = FACT.match(line)
        if not fact:
            return
        key, value = fact["key"].strip().lower(), fact["value"].strip()
        if found := URL.search(value):
            self.add_link(fact["key"].strip(), found[0])
            return
        for book in self.targets():
            if key.startswith("isbn"):
                for isbn in ISBN.findall(value):
                    if isbn not in book["isbn"]:
                        book["isbn"].append(isbn)
            elif key == "langue" and not book.get("langue"):
                book["langue"] = lang(value)
            elif key == "éditeur" and not book.get("editeur") and value:
                book["editeur"] = value
            elif key.startswith("format") and not book.get("format"):
                book["format"] = value
            elif key.startswith("édition") and not book.get("edition"):
                book["edition"] = value
            elif key in ("remarque", "application", "intérêt", "collection") or key.startswith("application"):
                note = f"{fact['key'].strip()} : {value}"
                book["note"] = f"{book['note']} · {note}" if book.get("note") else note

    def feed(self, lines: list[str]) -> None:
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if heading := HEADING.match(line):
                self.heading(len(heading[1]), heading[2])
            elif line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
                header, rows, i = cells(line), [], i + 2
                while i < len(lines) and lines[i].strip().startswith("|"):
                    rows.append(cells(lines[i]))
                    i += 1
                if header and header[0] == "ID":
                    self.table(header, rows)
                continue
            elif line:
                self.text(line)
            i += 1


def paragraphs(lines: list[str]) -> list[str]:
    """Join the lines of a wrapped paragraph (the list wraps its notes at ~60 characters)."""
    out: list[str] = []
    for raw in lines:
        line = raw.strip()
        prev = out[-1] if out else ""
        joinable = bool(line and prev) and not any(
            x.startswith(("#", "|", "-", "http")) or (x is prev and x.endswith(":")) for x in (line, prev)
        )
        if joinable:
            out[-1] = f"{prev} {line}"
        else:
            out.append(line)
    return out


def toml_value(value) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {toml_value(v)}" for k, v in value.items()) + " }"
    return json.dumps(value, ensure_ascii=False)  # a JSON string is a valid TOML basic string


def to_toml(books: list[dict], source: str) -> str:
    out = [
        "# Catalogue des livres du Garage (page « 📚 Livres »).",
        f"# Créé depuis {source} ; à compléter à la main.",
        "# Statut automatique (présent dans la Bibliothèque ou le Garage) ; pour le corriger :",
        '#   trouve = ["où il est"]  ou  absent = true',
        "",
    ]
    for book in books:
        out.append("[[livre]]")
        out += [f"{key} = {toml_value(book[key])}" for key in ORDER if book.get(key)]
        out.append("")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("liste", type=Path, help="liste Markdown (format Codex)")
    parser.add_argument("catalogue", type=Path, help="catalogue.toml à créer")
    args = parser.parse_args(argv)
    if args.catalogue.exists():
        sys.exit(f"{args.catalogue} existe déjà : il a pu être corrigé à la main, il n'est pas remplacé.")
    reader = Parser()
    reader.feed(paragraphs(args.liste.read_text(encoding="utf-8").splitlines()))
    books = list(reader.books.values())
    if not books:
        sys.exit(f"Aucun livre (tableau dont la première colonne est ID) dans {args.liste}")
    args.catalogue.parent.mkdir(parents=True, exist_ok=True)
    args.catalogue.write_text(to_toml(books, args.liste.name), encoding="utf-8")
    print(f"{len(books)} livres -> {args.catalogue}")


if __name__ == "__main__":
    main()
