"""Shared helpers of the maintenance scripts: the vehicle folder argument, the PDF walk, the language guess."""

import argparse
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pdfbundle import Bundle, BundleError, is_bundle_name

INDEX = Path("_index")


def vehicle_dir(value: str) -> Path:
    """Argparse type: the folder of a vehicle of the garage (it has an `_index` sub-folder)."""
    path = Path(value).expanduser().resolve()
    if not (path / INDEX).is_dir():
        raise argparse.ArgumentTypeError(f"{value} n'est pas un dossier de véhicule (pas de sous-dossier _index)")
    return path


def vehicle_parser(description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("vehicule", type=vehicle_dir, help="dossier du véhicule, ex. ~/Dropbox/Garage_Cedric/HDJ100")
    return parser


@dataclass(frozen=True)
class Source:
    """A document of the vehicle: a PDF, or one section of a `.manuel.zip` (`<dir>/X.manuel.zip/EC.pdf`)."""

    rel: str
    name: str
    title: str
    size: int
    path: Path  # the PDF, or the archive holding the section
    part: str | None = None

    def open(self) -> Any:
        """The document opened with PyMuPDF (a section is read from the archive, nothing is extracted to disk)."""
        import pymupdf

        if self.part is None:
            return pymupdf.open(self.path)
        with Bundle(self.path) as bundle:
            return pymupdf.open(stream=bundle.read(self.part), filetype="pdf")


def all_documents(root: Path) -> list[Source]:
    """Every PDF and every section of the `.manuel.zip` of the vehicle, hidden files and folders left out.

    A damaged archive is reported on stderr and skipped."""
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for f in filenames:
            path = Path(dirpath) / f
            if f.startswith("."):
                continue
            rel = path.relative_to(root).as_posix()
            if f.lower().endswith(".pdf"):
                found.append(Source(rel, f, path.stem, path.stat().st_size, path))
            elif is_bundle_name(f):
                try:
                    with Bundle(path) as bundle:
                        found += [
                            Source(
                                f"{rel}/{p.file}", p.file, f"{bundle.manifest.title} — {p.label}", p.size, path, p.file
                            )
                            for p in bundle.parts
                        ]
                except BundleError as exc:
                    print(f"  archive ignorée : {rel} ({exc})", file=sys.stderr)
    return sorted(found, key=lambda s: s.rel)


def sample_pages(count: int) -> list[int]:
    """Up to three pages spread over the document (first, quarter, half), enough to guess its language."""
    return sorted({0, count // 4, count // 2, 3 * count // 4, count - 1} & set(range(count)))[:3]


def guess_lang(sample: str, french: Iterable[str], english: Iterable[str]) -> str:
    sample = sample.lower()
    fr = sum(sample.count(w) for w in french)
    en = sum(sample.count(w) for w in english)
    return "FR" if fr > en else "EN" if en > fr else "?"
