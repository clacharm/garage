"""Open a document of the reader in the system viewer (Preview on macOS, the default PDF viewer on Linux).

Only the sources the reader itself may open are accepted (a vehicle document, a `.manuel.zip` section, a Bibliothèque
PDF); a section is first written to a temporary file, since the system viewer cannot read inside the archive."""

import subprocess  # noqa: S404 - only `open` / `xdg-open` on a file the app resolved itself
import sys
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from garage import config, library, reader, vehicles


def launch(path: Path) -> None:  # replaced in tests
    command = ["open", str(path)] if sys.platform == "darwin" else ["xdg-open", str(path)]
    subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603


def resolve(src: str) -> Path | None:
    if not reader.valid(src):
        return None
    parts = urlsplit(src)
    if parts.path.startswith("/bibliotheque/fichier/"):
        pieces = parts.path.split("/")
        if "section" not in pieces:
            return library.pdf_path(int(pieces[3]))
        data = library.section_bytes(int(pieces[3]), int(pieces[5]))
        if data is None:
            return None
        out = Path(tempfile.gettempdir()) / "garage-sections" / f"bibliotheque-{pieces[3]}-{pieces[5]}.pdf"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        return out
    root = config.data_dir()
    veh = unquote(parts.path.split("/")[2])
    vroot = vehicles.vehicle_root(root, veh) if root else None
    rel = (parse_qs(parts.query).get("path") or [""])[0]
    if vroot is None or not rel:
        return None
    if full := vehicles.safe_file(vroot, rel):
        return full
    section = vehicles.safe_section(vroot, rel)
    if section is None:
        return None
    out = Path(tempfile.gettempdir()) / "garage-sections" / section[0].stem / section[1]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(vehicles.read_section(*section))
    return out


def open_in_system(src: str) -> Path | None:
    path = resolve(src)
    if path is not None:
        launch(path)
    return path
