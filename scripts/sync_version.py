#!/usr/bin/env python3
"""Copy the version of pyproject.toml (the one place to change it) into every other file that carries it.

    uv run python scripts/sync_version.py           write it into the package, Tauri, Cargo, npm files and their locks
    uv run python scripts/sync_version.py --check   only compare: exit 1 if a file disagrees, nothing written

Run by build-desktop.sh before each build. To release: change `version` in pyproject.toml, add its section to
CHANGELOG.md, run this script, commit, `git tag vX.Y.Z`.
"""

import re
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# file -> (pattern of its own version, how many times it appears); groups 1 and 2 surround the version
TARGETS = {
    "src/garage/__init__.py": (r'(?m)^(__version__\s*=\s*")[^"]+(")', 1),
    "desktop/src-tauri/Cargo.toml": (r'(?m)^(version\s*=\s*")[^"]+(")', 1),
    "desktop/src-tauri/tauri.conf.json": (r'("version"\s*:\s*")[^"]+(")', 1),
    "desktop/package.json": (r'("version"\s*:\s*")[^"]+(")', 1),
    # the locks record the version of the project itself too
    "desktop/src-tauri/Cargo.lock": (r'(name = "garage-desktop"\nversion = ")[^"]+(")', 1),
    "desktop/package-lock.json": (r'("name": "garage-desktop",\s*"version": ")[^"]+(")', 2),
    "uv.lock": (r'(name = "garage"\nversion = ")[^"]+(")', 1),
}


def project_version(repo: Path = REPO) -> str:
    return tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def sync(repo: Path = REPO, check: bool = False) -> list[str]:
    """The files whose version differs from pyproject.toml (rewritten unless `check`)."""
    version = project_version(repo)
    differing = []
    for rel, (pattern, expected) in TARGETS.items():
        path = repo / rel
        if not path.is_file():
            continue  # a lock not generated yet
        text = path.read_text(encoding="utf-8")
        new, count = re.subn(pattern, rf"\g<1>{version}\g<2>", text, count=expected)
        if count != expected:
            sys.exit(f"ligne de version introuvable dans {rel}")
        if new != text:
            differing.append(rel)
            if not check:
                path.write_text(new, encoding="utf-8")
    return differing


def main(argv: list[str]) -> None:
    check = "--check" in argv
    version = project_version()
    differing = sync(check=check)
    for rel in differing:
        print(f"  {rel}{' : version différente' if check else ' -> ' + version}")
    if check and differing:
        sys.exit(f"versions différentes de pyproject.toml ({version}) : lancer scripts/sync_version.py")
    print(f"version {version}")


if __name__ == "__main__":
    main(sys.argv[1:])
