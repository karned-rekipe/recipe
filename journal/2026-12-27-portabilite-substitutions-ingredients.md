# 2026-12-27 — Références de substitution des ingrédients

## Contexte
La portabilité vérifiait les groupes et rayons des ingrédients, mais pouvait importer un profil de substitution désignant un ingrédient absent.

## Changement
Recipe vérifie les UUID de substitution avant écriture et les relit après import. Une référence peut être résolue dans l’archive ou dans le foyer cible ; les substitutions réciproques restent possibles.

## Impact
Une archive contenant une référence de substitution introuvable est refusée avant écriture. Ce contrôle local ne valide pas les références entre domaines.
