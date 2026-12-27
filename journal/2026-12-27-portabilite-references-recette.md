# 2026-12-27 — Références locales des recettes portables

## Contexte
Une sous-recette ou un élément du catalogue peut être absent ou apparaître après la recette qui le référence dans le fichier portable.

## Changement
La simulation vérifie les références locales et les cycles de sous-recettes. L'application conserve les documents sur disque et importe les sous-recettes avant leurs parents, puis relit les références.

## Impact
Recipe vérifie les liens qu'il possède ; les références vers les autres domaines nécessitent encore leurs propres contrats. Le dry-run et la confirmation de portabilité restent obligatoires.
