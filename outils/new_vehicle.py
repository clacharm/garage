#!/usr/bin/env python3
"""Create the folder of a new vehicle with the standard structure of the garage (same code as « Ajouter un véhicule »).

Usage: uv run python outils/new_vehicle.py <Garage_Cedric>/<Dossier> "<Marque Modèle>"
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from garage.creation import Refused, build  # noqa: E402 - the package lives in src/


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dossier", type=Path, help="dossier à créer, ex. ~/Dropbox/Garage_Cedric/Spring")
    parser.add_argument("nom", nargs="?", help="marque et modèle (par défaut : le nom du dossier)")
    args = parser.parse_args(argv)
    target = args.dossier.expanduser().resolve()
    try:
        build(target.parent, target.name, args.nom or target.name)
    except Refused as exc:
        sys.exit(str(exc))
    print(f"✅ {args.nom or target.name} → {target}")


if __name__ == "__main__":
    main()
