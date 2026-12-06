"""Text of an invoice or a quote: the text layer of a PDF, else OCR (Tesseract) of the scanned pages or the photo.

Everything runs on this machine with external programs: `pdftotext` and `pdftoppm` (poppler) and `tesseract` with the
French language. The rpm depends on them; on a Mac, `brew install poppler tesseract tesseract-lang`.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

PDF = {".pdf"}
IMAGES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}
READABLE = PDF | IMAGES
MIN_TEXT = 80  # fewer characters in the text layer: a scan, read it with OCR
MAX_PAGES = 4
EXTRA_PATHS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")  # a Mac app does not get the shell's PATH
INSTALL = (
    "Fedora : sudo dnf install tesseract tesseract-langpack-fra poppler-utils"
    " · Mac : brew install poppler tesseract tesseract-lang"
)


class Unreadable(Exception):
    """The file cannot be read here (message in French for the person)."""


def tool(name: str) -> str | None:
    path = os.pathsep.join([os.environ.get("PATH", ""), *EXTRA_PATHS])
    return shutil.which(name, path=path)


def missing_tools() -> list[str]:
    return [name for name in ("pdftotext", "pdftoppm", "tesseract") if tool(name) is None]


def _run(args: list[str], timeout: int = 120) -> str:
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise Unreadable(f"{Path(args[0]).name} n'a pas fini à temps.") from None
    if done.returncode != 0:
        raise Unreadable(f"{Path(args[0]).name} : {done.stderr.strip()[:300] or 'échec'}")
    return done.stdout


def _tesseract(image: Path) -> str:
    exe = tool("tesseract")
    if exe is None:
        raise Unreadable(f"Tesseract n'est pas installé ({INSTALL}).")
    # psm 6: one block of text, as an invoice table; spaces kept so that the columns stay apart
    return _run([exe, str(image), "stdout", "-l", "fra+eng", "--psm", "6", "-c", "preserve_interword_spaces=1"])


def page_count(path: Path) -> int:
    """Pages of a PDF (at most MAX_PAGES are shown); 0 when it cannot be told."""
    exe = tool("pdfinfo")
    if exe is None:
        return 0
    try:
        info = _run([exe, str(path)], timeout=30)
    except Unreadable:
        return 0
    found = next((line.split(":", 1)[1] for line in info.splitlines() if line.startswith("Pages:")), "0")
    return min(int(found.strip() or 0), MAX_PAGES)


def page_png(path: Path, page: int, dpi: int = 110) -> bytes:
    """One page of a PDF as a PNG image, for the preview (the app window may have no PDF viewer)."""
    exe = tool("pdftoppm")
    if exe is None:
        raise Unreadable(f"pdftoppm n'est pas installé ({INSTALL}).")
    with tempfile.TemporaryDirectory(prefix="garage-page-") as tmp:
        out = Path(tmp) / "page"
        _run([exe, "-r", str(dpi), "-png", "-singlefile", "-f", str(page), "-l", str(page), str(path), str(out)])
        return out.with_suffix(".png").read_bytes()


def read(path: Path) -> tuple[str, str]:
    """(text, how it was read: « texte du PDF » or « OCR »)."""
    suffix = path.suffix.lower()
    if suffix in IMAGES:
        return _tesseract(path), "OCR"
    if suffix not in PDF:
        raise Unreadable(
            f"Format non lu : {suffix or 'sans extension'} (PDF, JPEG, PNG). Une photo HEIC : l'exporter en JPEG."
        )
    pdftotext = tool("pdftotext")
    if pdftotext is None:
        raise Unreadable(f"pdftotext n'est pas installé ({INSTALL}).")
    text = _run([pdftotext, "-layout", "-l", str(MAX_PAGES), str(path), "-"])
    if len(text.strip()) >= MIN_TEXT:
        return text, "texte du PDF"
    pdftoppm = tool("pdftoppm")
    if pdftoppm is None:
        raise Unreadable(f"pdftoppm n'est pas installé ({INSTALL}).")
    with tempfile.TemporaryDirectory(prefix="garage-ocr-") as tmp:
        _run([pdftoppm, "-r", "300", "-gray", "-png", "-l", str(MAX_PAGES), str(path), str(Path(tmp) / "page")])
        pages = sorted(Path(tmp).glob("page*.png"))
        return "\n\f".join(_tesseract(p) for p in pages), "OCR"
