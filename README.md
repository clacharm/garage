# Garage de Cédric

Documentation technique de chaque véhicule (Toyota HDJ100, Fiat Scudo, Nissan Note, Dacia Spring…) : recherche plein
texte dans les manuels, catalogue de pièces (EPC), lecture des PDF en français et en anglais côte à côte ; carnet
d'entretien, journal de bord des interventions, factures, livres et manuels constructeurs.

Application autonome, comme `bibliotheque` et `bookai` : une fenêtre native (Tauri 2) et un serveur Python embarqué
(FastAPI, PyInstaller). Les **données** (PDF, index SQLite, carnet) sont dans Dropbox, dans `Garage_Cedric` ;
l'**application** est dans ce dépôt. Mac et Linux (Fedora fabrique l'rpm avec le même script).

Trois endroits, trois rôles : ce dépôt contient le **code** (application et scripts), le dossier Dropbox `Garage_Cedric`
contient **toutes les données** (manuels, index, carnet, journal), l'application installée (rpm, .app) sert de
**lanceur**.

## Données

Un dossier par véhicule, avec un sous-dossier `_index/` (base `bibliotheque.db` : tables `document`, `page_fts`, `epc`,
`epc_fts` ; nom affiché dans `nom.txt`), les familles de documents (`01_Repair_Manual`, `05_EPC`…), `_traductions_FR/`,
`_fiches/`, `_vehicule/` et `vehicule.toml` (identité : marque, modèle, codes… ; `possede = true` pour mes véhicules).
Les dossiers qui commencent par `_` et ont un `_index/` sont de la documentation commune, listée à part.
À la racine de `Garage_Cedric` : `_carnet/` (carnet SQLite), `_garage/panier/` (pages mises de côté dans le lecteur),
`_livres/` (catalogue des livres). Les données privées ne vont jamais dans ce dépôt.

L'emplacement du dossier `Garage_Cedric` dépend de la machine. Au premier lancement, la page **Réglages** le demande
(les emplacements habituels de Dropbox sont reconnus). Ordre de priorité : variable `GARAGE_DATA`, réglage de la
machine (`~/Library/Application Support/Garage/settings.toml` sur Mac, `~/.config/garage/settings.toml` sur Linux),
puis Dropbox. La clé de l'API Anthropic (assistant IA) se règle sur la même page ; elle reste sur la machine (fichier
en mode 600), jamais dans Dropbox.

## Carnet d'entretien et journal de bord

Deux outils distincts, chacun atteint depuis la page du véhicule, sa carte sur l'accueil et l'en-tête :

- **📒 Carnet d'entretien** (`/v/<véhicule>/carnet`) : base SQLite `Garage_Cedric/_carnet/carnet.db` — fiche du
  véhicule, entretiens (avec lignes de pièces et facture liée), relevés de kilométrage, pièces, matériel, échéances,
  pense-bête et carnet d'adresses communs. Chaque sorte d'enregistrement est décrite une fois dans `carnet.KINDS`.
  Les factures et devis (`_vehicule/Factures`, `_vehicule/Devis_Factures`) sont lus sur la machine (texte du PDF ou
  OCR Tesseract) et préremplissent un entretien.
- **🛠️ Journal de bord** (`/v/<véhicule>/journal`) : une fiche Markdown par intervention (réparation, entretien,
  diagnostic, modification) dans `<véhicule>/_vehicule/carnet/<date>-<titre>/fiche.md`, avec photos, pages de manuel
  mises de côté depuis le lecteur et conseil de l'assistant IA (Anthropic : estimation et plafond confirmé avant
  l'envoi, coût réel affiché, conversation de suivi gardée avec la fiche).

« 🔎 Rechercher partout » (en-tête) cherche dans le carnet, le texte des factures et les manuels de tous les véhicules.

## Livres : page « 📚 Livres »

Catalogue des livres de mécanique et d'électronique auto dans `Garage_Cedric/_livres/catalogue.toml` (créé depuis la
liste « Codex » par `uv run python outils/livres.py <liste.md> <catalogue.toml>`, puis tenu à la main). Pour chaque
livre, la page dit s'il est **présent** et où : dans la **Bibliothèque** (sa base `library.db`, lue seulement : variable
`GARAGE_BIBLIOTHEQUE_DB`, sinon la plus récente de `~/Library/Application Support/Bibliotheque/` et
`~/PROJET_INFO/bibliotheque/data/`) ou dans un véhicule du Garage (lien direct vers le PDF), par ISBN ou par titre ;
sinon il est **à chercher**, avec ses liens (éditeur, PDF libre, accès Lyon 1). Les fichiers ne bougent pas. Corriger
un statut dans le catalogue : `trouve = ["où il est"]` ou `absent = true`.

## Constructeurs et ajout d'un véhicule

« 🏭 Constructeurs » liste par marque les manuels constructeurs du rayon `Auto/Manuels-constructeurs` de la
Bibliothèque (même `library.db`), mes marques en premier (d'après `vehicule.toml`), et les ouvre sur place :
`/bibliotheque/fichier/<id>` ne sert qu'un PDF enregistré dans la Bibliothèque. « ➕ Ajouter un véhicule » crée le
dossier d'un de mes véhicules (même code que `outils/new_vehicle.py` : `src/garage/creation.py`) avec son
`vehicule.toml` (`possede = true`), son index vide et sa fiche dans le carnet.

## Manuels en sections : `.manuel.zip`

Un manuel découpé en plusieurs PDF peut être rangé en **un seul fichier** `<Titre>.manuel.zip` : une archive zip avec
un `manifest.json` (titre, marque, modèle, codes, et pour chaque section son libellé et l'empreinte SHA-1 du PDF
d'origine). Format et outils dans le dépôt voisin `../pdfbundle` (`uv run pdfbundle pack|info|verify|unpack`), lu aussi
par l'application Bibliothèque. Dans le Garage, chaque section compte comme un document : chemin
`<dossier>/<Titre>.manuel.zip/<section>.pdf`, indexée, cherchée, ouverte à la bonne page et appariée FR/EN comme un PDF,
sans rien extraire sur le disque.

## Entretien des données : `outils/`

La **construction des index** (extraction du texte des PDF avec PyMuPDF), l'inventaire, les liaisons, la recherche en
ligne de commande et la création d'un véhicule sont des scripts à part, dans `outils/` (une seule copie, ici dans le
dépôt), qui prennent le dossier du véhicule : `uv run python outils/build_index.py ~/Dropbox/Garage_Cedric/HDJ100`.
Voir `outils/README.md`. L'application lit les index existants ; un PDF ajouté depuis la page d'un véhicule entre
directement dans son index.

## Développement

```bash
uv sync                            # pdfbundle vient du dépôt voisin ../pdfbundle
uv run pytest                      # tests (dont ceux des outils, avec un vrai PDF)
uv run ruff check . && uv run ruff format .
GARAGE_DATA=~/Dropbox/Garage_Cedric PYTHONPATH=src uv run uvicorn garage.web.app:app --port 8070
```

Port de développement : **8070** (plage réservée aux serveurs : 8000-8099). Le serveur n'écoute que sur 127.0.0.1.

## Construire l'application

```bash
scripts/build-desktop.sh            # .app et .dmg sur Mac ; AppImage, deb, rpm sur Linux -> dist/<version>/
sudo dnf install dist/0.11.0/Garage-0.11.0-1.x86_64.rpm   # Fedora : installe ou met à jour (menu + icône)
```

L'icône vient de `desktop/icon/icon.svg` : après une modification,
`rsvg-convert -w 1024 desktop/icon/icon.svg -o desktop/icon.png`, puis
`cd desktop && npx tauri icon icon.png -o src-tauri/icons`.

Prérequis : Rust (rustup), Node ≥ 20, uv. Lecture des factures : `tesseract` (+ français) et poppler
(`pdftotext`, `pdftoppm`, `pdfinfo`) ; le rpm les installe, sur Mac `brew install poppler tesseract tesseract-lang`.
Tauri ne compile pas pour macOS depuis Linux : construire sur chaque système.
Sur Fedora : `sudo dnf install webkit2gtk4.1-devel libappindicator-gtk3-devel librsvg2-devel patchelf rpm-build`.

L'application Mac n'est pas signée : après une copie sur une autre machine,
`xattr -dr com.apple.quarantine /Applications/Garage.app`.

## Versions

Un seul numéro pour toute l'application, affiché en bas de chaque page et par `/api/health`. Il ne s'écrit qu'à un
endroit : `version` dans `pyproject.toml`. `scripts/sync_version.py` le recopie dans `src/garage/__init__.py`,
`tauri.conf.json`, `Cargo.toml`, `package.json` et les verrous (`Cargo.lock`, `package-lock.json`, `uv.lock`) ;
`scripts/build-desktop.sh` le lance avant chaque construction et refuse une version absente de `CHANGELOG.md`.
`scripts/sync_version.py --check` vérifie sans rien écrire (un test le fait aussi). Ce qui change à chaque version est
noté dans `CHANGELOG.md`, ce qui est prévu dans `ROADMAP.md` ; chaque version livrée a son tag git (`v0.11.0`).
