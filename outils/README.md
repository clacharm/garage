# outils — construction et entretien des données d'un véhicule

Scripts lancés à la main depuis ce dépôt (ils remplacent les copies de `_outils/` qu'avait chaque véhicule dans le
Dropbox). Ils fabriquent ce que l'application lit (index, inventaire, liaisons, catalogue de pièces) et prennent
toujours le **dossier du véhicule** (dans `Garage_Cedric`) en premier argument. PyMuPDF (groupe `outils`, installé
par `uv sync`) sert à `build_index.py` et `inventory.py`.

```bash
G=~/Dropbox/Garage_Cedric                     # Fedora : /mnt/data/cloud/dropbox/Garage_Cedric
uv run python outils/build_index.py $G/HDJ100     # -> _index/bibliotheque.db (documents, FTS5, pièces EPC)
uv run python outils/inventory.py $G/HDJ100       # -> _index/INVENTAIRE.md + inventaire.csv
uv run python outils/liaisons.py $G/HDJ100        # -> _index/LIAISONS.md (composant -> pages réelles)
uv run python outils/recherche.py $G/HDJ100 "blocage AND différentiel" --langue FR --famille 03_EWD --max 20
uv run python outils/new_vehicle.py $G/Spring "Dacia Spring"   # = « Ajouter un véhicule » de l'app
uv run python outils/livres.py <liste.md> $G/_livres/catalogue.toml   # catalogue de la page Livres
```

- `build_index.py` construit la nouvelle base à côté et ne remplace l'ancienne qu'une fois terminée : l'application
  peut rester ouverte. Il lit aussi les sections des `.manuel.zip` et ignore les anciens assemblages « tout-en-un /
  MANUEL ATELIER » (l'inventaire les garde).
- `../src/garage/schema.sql` : schéma pièces/connaissances, copié dans `_index/` de chaque nouveau véhicule ; utilisé
  quand le véhicule n'a pas le sien.
- Après avoir ajouté ou retiré des PDF : `build_index.py`, puis `inventory.py` et `liaisons.py`. Un PDF ajouté depuis
  la page du véhicule dans l'application entre directement dans l'index (texte lu par `pdftotext`).

## hdj100/ — hors du dépôt

Les scripts propres au HDJ100 (récolte du catalogue de pièces, scripts ponctuels de constitution de sa bibliothèque)
restent sur la machine de l'auteur, dans `outils/hdj100/`, ignoré par Git. `build_index.py` charge
`05_EPC/epc_megazip.csv` s'il existe dans le dossier du véhicule.
