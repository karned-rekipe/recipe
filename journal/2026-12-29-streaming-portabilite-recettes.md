# 2026-12-29 — Index de portabilité Recettes

## Contexte

La validation et l'application conservaient les identifiants, positions et le
graphe des sous-recettes en mémoire pour chaque objet.

## Changement

Un index temporaire privé conserve les références, positions et dépendances.
L'ordre déterministe des sous-recettes et la détection des cycles sont calculés
sur cet index avant toute écriture ; les objets restent dans le fichier source.

## Impact

Les règles de collision et les réponses sont conservées. La liste des collisions,
la taille d'un objet et le chiffrement des temporaires restent des limites
indépendantes ; les autres domaines doivent aussi être pris en compte.
