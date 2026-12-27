# 2026-12-27 — Reprise des recettes dans un foyer neuf

## Contexte
La stratégie de foyer vide refusait un rejeu ou une reprise dès qu'une partie
des recettes de l'archive avait déjà été créée.

## Changement
Après vérification intégrale du flux, Recipe accepte une cible vide ou un
sous-ensemble déjà identique à l'archive. Tout objet supplémentaire ou modifié
bloque l'application avant écriture ; les objets manquants peuvent être créés.

## Impact
La reprise ne supprime ni n'écrase de données existantes. Le contrôle n'est
pas une transaction globale et la stratégie reste désactivée dans
l'orchestrateur tant que tous les domaines ne sont pas prêts.
