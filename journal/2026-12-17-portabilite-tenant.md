# 2026-12-17 — Contrat de portabilité Recipe

## Contexte

La portabilité complète d'un tenant exige un contrat public indépendant du
schéma de stockage interne pour catalogues, recettes et leurs UUID référentiels.

## Changement

Ajout des routes machine d'export, de simulation et d'import, protégées par le
scope OAuth2 `tenant:portability`, un tenant canonique explicite et un checksum
SHA-256 vérifié avant écriture. Le flux NDJSON est ordonné des catalogues vers les recettes. L'import repasse par les services applicatifs et refuse les collisions sauf stratégie merge.

## Impact

Nouvelles routes `/v1/portability/*`, schéma `1.0`, tests d'isolation,
d'intégrité et de rejeu. Aucun endpoint utilisateur existant ni schéma MongoDB
n'est modifié.
