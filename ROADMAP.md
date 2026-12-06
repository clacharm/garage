# Feuille de route

Une version par étape, dans l'ordre. Ce qui est livré passe dans `CHANGELOG.md` ; le numéro est affiché en bas de
chaque page de l'application. Changer de version : le numéro dans `pyproject.toml`, puis
`uv run python scripts/sync_version.py`.

## 0.1.0 — application autonome (livrée le 24 oct. 2026)
Recherche, catalogue de pièces, lecture FR/EN ; rpm Fedora avec icône ; suivi des versions.

## 0.2.0 — carnet, pense-bête et adresses (livrée le 24 oct. 2026)
Voir `CHANGELOG.md`.

## 0.3.0 — échéances et coûts (livrée le 24 oct. 2026)
Voir `CHANGELOG.md`.

## 0.4.0 — factures scannées (livrée le 24 oct. 2026)
Voir `CHANGELOG.md`.

## 0.5.0 — recherche partout, ajout de documents (livrée le 25 oct. 2026)
Voir `CHANGELOG.md`.

## 0.6.0 — ajout d'un véhicule depuis l'application (livrée le 25 oct. 2026)
Voir `CHANGELOG.md`.

## 0.7.0 à 0.10.0 — atelier, livres, constructeurs (faites le 28 nov. 2026, sur une autre machine)
- 0.7.0 : scripts d'entretien repris de `Garage_cedric/<véhicule>/_outils/` dans `outils/`, avec le dossier du
  véhicule en paramètre (index reconstruit sans coupure) ; manuels en sections `.manuel.zip` (`../pdfbundle`), essai
  réel sur le manuel Nissan Note E11 (42 sections, 129 -> 65 Mo, même index qu'avec les PDF séparés : 42 documents,
  4 773 pages) ; page « 📚 Livres » (43 livres importés de la liste Codex, 9 présents au départ) ; Constructeurs ;
  lecteur PDF intégré et panier ; carnet de bord Markdown ; modification de `vehicule.toml` et des notes ; assistant
  IA. L'ancien dossier local `Garage_cedric` a été mis à la corbeille, le job launchd EPC désactivé, les READMEs
  Dropbox mis à jour.
- 0.8.0 : assistant IA en conversation, recherche dans le document ouvert, liens vers une page, filtres.
- 0.9.0 : retrouver les documents d'un véhicule (références liées, « Ouvrir un document », familles nommées).
- 0.10.0 : manuels de la Bibliothèque en `.manuel.zip`, par section.

## 0.11.0 — réunion des deux lignes (6 déc. 2026)
Carnet d'entretien (SQLite) et journal de bord (Markdown) côte à côte, un seul code d'ajout de véhicule, une seule
version (`pyproject.toml`). Voir `CHANGELOG.md`.

## Plus tard
- Une seule identité par véhicule : aujourd'hui elle est à trois endroits (`vehicule.toml`, fiche du carnet
  d'entretien, `_vehicule/01_Identite_vehicule.md`), remplis ensemble à la création seulement.
- Relier une fiche du journal de bord et un entretien du carnet (aujourd'hui indépendants).
- Recherche plein texte dans les manuels constructeurs de la Bibliothèque (il faudrait les indexer).
- Lien vers la fiche d'un livre dans l'application Bibliothèque (le PDF s'ouvre déjà ; la fiche demande une adresse
  stable).
- Construction des index depuis l'application : aujourd'hui `outils/build_index.py <véhicule>` (PyMuPDF) ; un PDF
  ajouté depuis la page du véhicule est déjà indexé (`pdftotext`).
- Accès depuis l'iPad (même Wi-Fi) : réglage explicite, jamais par défaut.
