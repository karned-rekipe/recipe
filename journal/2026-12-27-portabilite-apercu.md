# 2026-12-27 — Aperçu de portabilité

## Contexte
L'administrateur doit connaître les changements avant de confirmer l'import et une simulation périmée ne doit pas être acceptée.

## Changement
La simulation décrit l'état cible nécessaire au contrôle de fraîcheur et, pour les domaines de données, les créations, modifications et éléments inchangés prévus.
Le calcul de l'action et de l'empreinte cible est isolé pour garder la validation lisible et respecter le contrôle de complexité.

## Impact
Le rapport reste sans écriture ; ces chiffres décrivent l'état lors de l'analyse et doivent être revérifiés avant application. Le domaine conserve la responsabilité de ses données et de ses validations.
