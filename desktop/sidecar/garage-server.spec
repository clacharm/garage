# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec of the `garage-server` sidecar (one file).

Bundles the garage package with its pages (web/templates, web/static), FastAPI, Jinja2 and uvicorn. The data (PDFs and
indexes of the vehicles) stays outside: it lives in Dropbox.

Usage: uv run pyinstaller desktop/sidecar/garage-server.spec
"""

import shutil
import struct
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata


def clear_execstack(src: str, dst: Path) -> Path:
    """Copy `src` to `dst` without the X bit of its PT_GNU_STACK segment.

    The libpython of the standalone Pythons (uv) asks for an executable stack; glibc >= 2.41 (Fedora 42+) then
    refuses to load it from PyInstaller's temporary folder ("cannot enable executable stack as shared object
    requires"). Same as `execstack -c`, without the external tool. Linux only: macOS has no such check.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    data = bytearray(dst.read_bytes())
    assert data[:4] == b"\x7fELF" and data[4] == 2, "ELF64 expected"
    e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 0x36)
    PT_GNU_STACK, PF_X = 0x6474E551, 0x1
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_flags = struct.unpack_from("<II", data, off)
        if p_type == PT_GNU_STACK and p_flags & PF_X:
            struct.pack_into("<I", data, off + 4, p_flags & ~PF_X)
            dst.write_bytes(data)
            print(f"executable stack bit removed: {dst.name}")
            break
    return dst


repo = Path(SPECPATH).resolve().parents[1]

datas, binaries, hiddenimports = [
    (str(repo / "src" / "garage" / "web" / "static"), "garage/web/static"),
    (str(repo / "src" / "garage" / "web" / "templates"), "garage/web/templates"),
    (str(repo / "src" / "garage" / "schema.sql"), "garage"),
], [], []
for pkg in ("garage", "pdfbundle", "jinja2", "multipart", "anthropic"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
hiddenimports += collect_submodules("uvicorn") + collect_submodules("garage.web")
for pkg in ("fastapi", "starlette", "anthropic", "pydantic"):
    try:
        datas += copy_metadata(pkg)
    except Exception:  # noqa: BLE001 - metadata is optional
        pass

a = Analysis(
    [str(repo / "desktop" / "sidecar" / "entry.py")],
    pathex=[str(repo / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest"],
)
if sys.platform.startswith("linux"):  # patched copy of libpython, see clear_execstack()
    a.binaries = [
        (name, str(clear_execstack(path, Path(workpath) / "patched" / name)), kind)
        if name.startswith("libpython") and kind == "BINARY"
        else (name, path, kind)
        for name, path, kind in a.binaries
    ]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="garage-server",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)
