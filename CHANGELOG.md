# Journal des versions

Une section par version, la plus récente en haut. Changer de version : mettre le numéro dans `pyproject.toml` (le seul
endroit où il s'écrit), remplir la section ici, `uv run python scripts/sync_version.py` (le recopie dans tous les
autres fichiers), commit, `git tag vX.Y.Z`, puis `scripts/build-desktop.sh`. Le numéro est affiché en bas de chaque
page de l'application.

- **X** (majeur) : les données changent de forme (il faut migrer le dossier `Garage_Cedric`).
- **Y** (mineur) : une fonction nouvelle (carnet d'entretien, factures…).
- **Z** (correctif) : une correction, sans fonction nouvelle.

Les versions 0.7.0 à 0.10.0 ont été faites en parallèle des versions 0.2.0 à 0.6.0, sur une autre machine (branche
`atelier-livres-constructeurs`, numérotée alors 0.5.0 à 0.8.0) ; la 0.11.0 réunit les deux.

## [Non publié]

### Corrigé

- Mise à jour depuis l'application : l'application ne se fermait pas avant le remplacement (sous
  macOS, la nouvelle version était installée mais l'ancienne restait ouverte, sans backend). Le
  sidecar PyInstaller tourne sous son propre chargeur : on remontait à ce chargeur au lieu de
  l'application. `app_process` remonte maintenant au premier ancêtre d'un autre exécutable.

## [0.12.0] - 2026-12-06

### Ajouté

- **Mise à jour depuis l'application** (Réglages → Mise à jour) : « Rechercher une mise à jour » lit la dernière
  release GitHub (`clacharm/garage`) et, si elle est plus récente, propose de l'installer : rpm par `pkexec dnf
  install` sur Fedora (mot de passe administrateur demandé), application remplacée dans `/Applications` sur le Mac,
  deb et AppImage pris en charge aussi ; le Garage redémarre ensuite. Module `garage.updater`, le même que dans
  bookai et bibliotheque.
- `scripts/release.sh` : construit les paquets de la version taguée et les joint à la release GitHub (AppImage, deb,
  rpm sur Fedora ; .dmg sur Mac).

### Modifié

- `pdfbundle` vient de GitHub (`clacharm/pdfbundle`, tag v0.1.0) au lieu du dossier voisin `../pdfbundle` : le dépôt
  se construit seul, sur la Fedora comme ailleurs.
- Dépôt prêt à être public : les scripts propres au HDJ100 (`outils/hdj100/`) restent sur la machine de l'auteur,
  hors de Git ; les tests utilisent un VIN, un kilométrage et un garage fictifs.

## [0.11.0] - 2026-12-06

Réunion des deux lignes : carnet, factures, rappels et adresses (0.2.0–0.6.0) avec livres, constructeurs, lecteur,
journal de bord et assistant IA (0.7.0–0.10.0). Rien n'est perdu de part et d'autre.

### Ajouté
- **Rechercher partout** (et la recherche d'un véhicule) trouve aussi les fiches du **journal de bord** (titre, type,
  date, texte), avec un extrait surligné ; les pages de manuels trouvées s'ouvrent dans le lecteur intégré (sections
  de `.manuel.zip` comprises) au lieu du PDF brut.
- **➕ Ajouter un véhicule** demande aussi la marque et le modèle : ils vont dans `vehicule.toml`, avec l'année, la
  motorisation, le VIN, l'immatriculation et la date d'achat, pour que les manuels de la marque passent en tête dans
  Constructeurs.
- `scripts/sync_version.py --check` : compare sans rien écrire.

### Changé
- Le carnet de bord Markdown de la 0.7.0 s'appelle **🛠️ Journal de bord** et passe à `/v/<véhicule>/journal` ;
  `/v/<véhicule>/carnet` reste le **📒 carnet d'entretien** (SQLite). Les deux sont atteints depuis l'accueil (carte de
  chaque véhicule), la page du véhicule, l'en-tête et l'un depuis l'autre. Les fiches restent où elles sont
  (`<véhicule>/_vehicule/carnet/`) : aucune donnée ne bouge.
- Un seul code de création d'un véhicule (`garage.creation`, utilisé par l'application et `outils/new_vehicle.py`) :
  structure, index vide, `nom.txt`, fiche du carnet (0.6.0), plus `vehicule.toml` (`possede = true`), le schéma
  pièces livré avec l'application (plus besoin du dossier HDJ100) et `_index/README.md` (0.7.0). Les noms de dossier
  suivent la règle de la 0.6.0 ; un refus renvoie le formulaire avec le code 400.
- `outils/` : les scripts remaniés de la 0.7.0 (`_common.py`, sections `.manuel.zip`, index remplacé une fois complet,
  testés) ; les récolteurs EPC de la 0.1.0, qui prennent le dossier du véhicule, dans `outils/hdj100/` ; les scripts
  ponctuels dans `outils/hdj100/historique/`.
- Version : `pyproject.toml` est la seule source ; `scripts/sync_version.py` la recopie dans `src/garage/__init__.py`,
  Tauri, Cargo, npm et les verrous (`Cargo.lock`, `package-lock.json`, `uv.lock`). `scripts/version.sh` est retiré ;
  `build-desktop.sh` lance `sync_version.py`, refuse une version sans section dans ce journal et range toujours les
  paquets dans `dist/<version>/`. Le correctif Fedora 42+ (libpython sans pile exécutable) est gardé.
- Nom affiché d'un dossier : `_index/nom.txt` s'il existe, sinon le nom du dossier (véhicule) ou le titre de son
  README (documentation commune).
- Icône : la clé à molette orange sur fond ardoise (`desktop/icon/icon.svg`) ; `desktop/icon.svg` est retiré.

## [0.10.0] - 2026-11-28

### Ajouté
- Manuels de la **Bibliothèque** rangés en `.manuel.zip` : chacun liste ses sections (menu pour les longs) ; une
  section s'ouvre dans le lecteur (`/bibliotheque/fichier/<id>/section/<n>`, lue dans l'archive) ou dans le
  visionneur du système.

## [0.9.2] - 2026-11-28

### Corrigé
- Lecteur : les dessins scannés s'affichent de nouveau (décodeurs wasm de pdf.js pour CCITT/JBIG2 et JPEG 2000,
  polices, cmaps et profils de couleur servis et transmis).

### Ajouté
- Défilement continu des pages à la souris ou au pavé (pages dessinées à mesure qu'elles apparaissent, numéro de page
  suivi) ; bouton pour ouvrir le document dans le visionneur du système.

## [0.9.1] - 2026-11-28

### Corrigé
- Le lecteur s'ouvre à la page 1 quand le champ page est vide (le formulaire était refusé).
- Les erreurs sont des pages HTML en français avec boutons Retour et Garage (JSON gardé pour `/api`).

### Ajouté
- Bouton « ← Retour » dans l'en-tête de chaque page et raccourcis ⌘[ / ⌥← (la fenêtre de l'application n'a pas de
  bouton précédent).

## [0.9.0] - 2026-11-28

Retrouver les documents d'un véhicule.

### Ajouté
- Les références comme « RM616E p. 1081 » ou « (NCF258E, p. 266) » dans les fiches, les notes et les réponses de
  l'assistant sont des liens qui ouvrent le manuel à cette page dans le lecteur (l'original plutôt qu'une traduction,
  le manuel complet plutôt qu'un extrait).
- Page du véhicule : « 📖 Ouvrir un document » par référence ou titre (complétion) et page.
- Page des documents : une section par famille nommée en clair (Manuels de réparation, Schémas électriques…), avec le
  sous-dossier, la référence, le nombre de pages et des boutons « 📖 » qui ouvrent le document à une page tapée ;
  champ de filtre plus large.

## [0.8.1] - 2026-11-28

### Corrigé
- Assistant : répondre à un conseil déjà enregistré dans la fiche le reprend comme début de l'échange (au lieu de
  l'envoyer deux fois dans le texte de la fiche) ; une nouvelle conversation laisse un échange vide, pour que le
  conseil enregistré ne soit pas repris.

## [0.8.0] - 2026-11-28

### Ajouté
- **Assistant IA en conversation** : l'échange est gardé avec la fiche (`assistant.json`) ; une réponse renvoie toute
  la conversation au même modèle (images dans le premier message, cache de prompt), avec estimation, plafond et
  attente visible ; le coût réel compte les lectures et écritures du cache ; chaque réponse s'enregistre dans la fiche
  avec sa question ; « Nouvelle conversation ».
- **Lecteur** : recherche dans tout le PDF ouvert (résultats par page avec un extrait, clic pour y aller) ;
  « 🔗 Lien » copie un lien Markdown vers la page affichée, à coller dans une fiche ou une note.
- Éditeur de fiche : une page mise de côté peut être insérée comme simple lien.
- Champs de filtre sur les documents d'un véhicule, les marques, les manuels d'une marque et le carnet de bord.

## [0.7.1] - 2026-11-28

### Corrigé
- Assistant : attente visible (modèle, secondes) et bouton verrouillé après l'envoi, pour qu'une réponse lente ne
  passe pas pour un clic perdu ni ne parte deux fois.

## [0.7.0] - 2026-11-28

Scripts d'entretien, `.manuel.zip`, livres, constructeurs, lecteur, carnet de bord, assistant IA.

### Ajouté
- `outils/` : `build_index`, `inventory`, `liaisons`, `recherche`, `new_vehicle`, `livres`, qui prennent le dossier du
  véhicule (repris de `Garage_cedric/<véhicule>/_outils`) ; scripts ponctuels HDJ100 archivés tels qu'ils ont tourné.
  L'index est reconstruit à côté de l'ancien, puis échangé.
- **`.manuel.zip`** (`pdfbundle`) : chaque section est indexée, cherchée, lue et appariée FR/EN comme un PDF.
- **📚 Livres** : catalogue `_livres/catalogue.toml` (importé de la liste Codex, liens de recherche), présent/absent
  d'après la `library.db` de la Bibliothèque et les index du Garage, cartes par catégorie, badges d'accès ; les livres
  propres à un véhicule sont sous Constructeurs.
- **🏭 Constructeurs** : les marques du rayon des manuels constructeurs de la Bibliothèque, les miennes en premier
  (d'après `vehicule.toml`), et par marque mes véhicules avec leurs livres et manuels ; les PDF de la Bibliothèque
  s'ouvrent sur place (`/bibliotheque/fichier/<id>`, PDF seulement).
- **Lecteur intégré** (pdf.js, hors ligne) pour tous les PDF, avec « 📌 Mettre de côté cette page » (panier).
- **Carnet de bord** par véhicule (réparation, entretien, diagnostic, modification ; devenu « Journal de bord » en
  0.11.0) : fiches Markdown avec en-tête, photos et pages mises de côté (image + lien vers la page d'origine).
- Modification des données de mes véhicules : `vehicule.toml`, notes et tableaux CSV de `_vehicule`.
- « Ajouter un véhicule » (squelette commun avec `outils/new_vehicle.py`), documentation commune à part sur l'accueil,
  icône clé à molette, numéro de version à un seul endroit (`scripts/sync_version.py`).
- **Assistant IA** dans une fiche : Claude Haiku/Sonnet/Opus/Fable, estimation et plafond confirmé avant l'envoi, coût
  réel affiché, repli côté serveur en cas de refus, réponse enregistrée dans la fiche ; clé API dans les réglages de
  la machine (mode 600), jamais dans Dropbox.

## [0.6.0] - 2026-10-25

### Ajouté
- **➕ Ajouter un véhicule** (carte sur l'accueil) : nom du dossier, nom affiché, et si on veut immatriculation, VIN,
  année, motorisation, date et kilométrage d'achat. Le dossier est créé dans les données avec la structure
  habituelle (12 familles, `_index` avec un index vide et `nom.txt`, `_fiches`, `_traductions_FR`, `_vehicule` :
  carte d'identité remplie, réparations, check-lists, `Factures/`, `Devis_Factures/`, `Photos/`) ; la fiche du carnet
  est remplie. Le véhicule apparaît aussitôt, prêt à recevoir ses documents.
- Noms de dossier refusés : espaces, accents, `_` au début (réservé à la documentation commune), dossier existant
  (même avec d'autres majuscules).

### Changé
- `outils/new_vehicle.py` utilise le même code que l'application (`garage.creation`) ; les fichiers CSV d'entretien,
  de références et de consommation ne sont plus créés (le carnet les remplace).
- Accueil : « aucun document » pour un véhicule dont l'index est vide, « index non construit » quand il manque.

## [0.5.0] - 2026-10-25

### Ajouté
- **🔎 Rechercher partout** (champ en haut de chaque page) : le carnet (entretiens, y compris leurs lignes de pièces,
  pièces, matériel, échéances, pense-bête, adresses) et le texte des factures déjà lues, de tous les véhicules, puis
  les premières pages trouvées dans les manuels de chaque véhicule. Sans tenir compte des accents ni des majuscules ;
  les mots trouvés sont surlignés.
- La recherche d'un véhicule montre aussi ce que son carnet contient, au-dessus des manuels ; un mot comme
  « 1HD-FTE » ou « cylinder-head » (syntaxe de recherche) est relancé entre guillemets au lieu d'une erreur.
- **➕ Ajouter un document (PDF)** sur la page d'un véhicule : rangé dans la famille choisie (ou dans
  `_traductions_FR/`), sans écraser un fichier, et son texte entre aussitôt dans la recherche (`pdftotext`). Un scan
  sans texte est rangé mais signalé comme non cherchable. `outils/build_index.py` le reprend lors d'une reconstruction.

### Corrigé
- Une facture dont le fichier a disparu ne sort plus dans la recherche.

## [0.4.0] - 2026-10-24

### Ajouté
- **🧾 Factures et devis** par véhicule (lien dans le carnet et dans le menu) : les fichiers de
  `<véhicule>/_vehicule/Factures/` et `Devis_Factures/`, et le dépôt de nouveaux fichiers (PDF, photo, scan), rangés
  dans `_vehicule/Factures/` sans jamais en écraser un.
- **Lecture sur l'ordinateur**, rien n'est envoyé ailleurs : la couche texte du PDF (`pdftotext`), sinon l'OCR
  Tesseract en français des pages scannées ou de la photo. Le texte lu est gardé dans le carnet.
- Valeurs proposées : devis ou facture, date, total TTC, kilométrage, VIN (comparé à la fiche), immatriculation,
  garage (reconnu parmi les adresses par son nom ou le domaine de son e-mail / site, sinon fiche d'adresse à créer,
  pré-remplie : adresse, téléphone, e-mail, site) et lignes (référence, libellé, quantité, prix unitaire TTC).
- **Créer l'entretien** depuis une facture : formulaire pré-rempli, lié à la facture (🧾 dans la liste des
  entretiens) ; on vérifie et corrige avant d'enregistrer.
- Aperçu des pages du PDF en images (la fenêtre de l'application n'a pas forcément de lecteur PDF).
- Formulaire d'entretien : ➕ ajouter et ✕ enlever des lignes de pièces sur place.
- Le rpm dépend de `tesseract`, `tesseract-langpack-fra` et `poppler-utils` (le deb de leurs équivalents).

## [0.3.0] - 2026-10-24

### Ajouté
- **Échéances** par véhicule : tous les X km et/ou tous les Y mois, avec la dernière fois (date, km). État calculé
  avec le dernier kilométrage connu : dépassée, bientôt (30 jours ou 1 000 km), ok, inconnue. Les échéances
  dépassées ou proches s'affichent sur l'accueil (et sur la carte du véhicule) ; noms proposés (vidange,
  distribution, contrôle technique, assurance…), intervalles à reprendre du manuel, jamais inventés.
- Un entretien peut **couvrir des échéances** : leur dernière fois devient sa date et son kilométrage.
- **Pièces d'un entretien en lignes** (référence, libellé, quantité, prix unitaire). Sans coût total saisi,
  l'entretien compte la somme de ses pièces.
- **Coûts par an** dans le carnet : garage, fait moi-même, matériel posé, total.

### Changé
- Un carnet créé par la 0.2.0 est mis à jour à l'ouverture : colonnes ajoutées, texte « pièces » converti en lignes.

## [0.2.0] - 2026-10-24

Le carnet : tout ce qui concerne les voitures elles-mêmes, à côté de leur documentation.

### Ajouté
- **Carnet** par véhicule (📒 sur l'accueil et sur la page du véhicule) : fiche (immatriculation, VIN, achat, pneus,
  références utiles), entretiens (fait par moi ou par un garage, lié à sa fiche d'adresse ; opérations, pièces, coût),
  relevés de kilométrage (le dernier kilométrage connu s'affiche), pièces (à trouver, commandée, trouvée, posée,
  référence), matériel (envisagé… posé). Ajouter, modifier, supprimer.
- **Pense-bête** : à faire / à ne pas oublier, par véhicule ou général, avec priorité et date ; coché quand c'est fait
  (l'historique reste). Sur la page d'accueil, dans chaque carnet et sur sa page.
- **Adresses** : garages, entreprises, casses, marques, contacts ; recherche et filtre par catégorie.
- Base `Garage_Cedric/_carnet/carnet.db` dans Dropbox (journal classique, sans fichiers -wal/-shm). À la première
  ouverture, elle reprend `_carnet/carnet-initial.toml` et ce qui existait dans `<véhicule>/_vehicule/` (références
  montées, historique d'entretien, consommation, VIN et immatriculation), sans les lignes d'exemple.
- **Documentation commune** : les dossiers qui commencent par `_` ont leur propre rubrique sur l'accueil, sans carnet ;
  leur nom affiché vient de `_index/nom.txt` (« Commun Mécanique et Logiciel »).

### Corrigé
- Le nom du dossier commun dépassait de sa carte sur l'accueil.

## [0.1.0] - 2026-10-24

Première version autonome, reprise du site `garage_webapp.py`.

### Ajouté
- Choix du véhicule, recherche plein texte dans les manuels, catalogue de pièces (EPC), parcours des documents,
  lecture FR/EN côte à côte, fiches Markdown.
- Dossier des données réglable par machine (Dropbox `Garage_Cedric`), page Réglages au premier lancement.
- Application de bureau : fenêtre Tauri 2 et serveur Python embarqué ; rpm pour Fedora, avec son icône (garage et
  clé, `desktop/icon.svg`). Le dossier des données se choisit au premier lancement.
- Fedora 42+ : libpython embarquée sans pile exécutable (sinon glibc refuse de la charger et le serveur ne démarre pas).
- Suivi des versions : `scripts/version.sh`, ce journal, numéro affiché en bas de page.
- `outils/` : les scripts de construction des données (index, inventaire, liaisons, EPC, nouveau véhicule), avant
  copiés dans chaque dossier véhicule du Dropbox, sont rangés une seule fois dans le dépôt. Le dossier Dropbox ne
  contient plus que des données (lanceurs `Garage.command`, `lancer_garage.sh` et anciens sites supprimés).

### Corrigé (par rapport à l'ancien site)
- Extraits de recherche échappés, liens `javascript:` des notes supprimés.
- Seuls les PDF, images et notes sont servis (plus les bases ni les fichiers cachés).
- Le serveur n'écoute que sur 127.0.0.1.
