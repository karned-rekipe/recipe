# 2026-12-26 — Export de portabilité Recipe par curseur

## Contexte
L'export chargeait chaque collection entière dans le processus avant de produire le premier objet.

## Changement
MongoDB utilise un curseur trié avec lots bornés ; un décompte distinct évite de charger la collection pour calculer l'en-tête ou contrôler un tenant vide. Une différence entre le nombre annoncé et le flux interrompt l'export. Les adaptateurs de test conservent leur chemin existant.

## Impact
La lecture MongoDB est progressive. La cohérence entre domaines lors d'écritures simultanées reste à traiter par le contrat global de portabilité.

## Validation
Un export depuis MongoDB local de 5 000 tags de test a produit 5 000 lignes ; le pic mesuré avec tracemalloc est de 0,2 Mio. Un second essai a exporté 101 documents de 200 Ko. Les bases temporaires ont été supprimées et leur absence vérifiée. Ces contrôles ne prouvent pas la cohérence inter-domaines.
