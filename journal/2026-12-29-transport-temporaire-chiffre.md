# 2026-12-29 — Volume temporaire chiffré des transports locaux

## Contexte
Le superviseur Recipe démarre les transports REST et MCP dans des processus distincts. Le descripteur du volume temporaire chiffré doit rester disponible dans chaque processus.

## Changement
Lorsque le lanceur local fournit le volume chiffré épinglé, le superviseur transmet explicitement son descripteur à ses deux transports et refuse un chemin inattendu. Le rechargement automatique Uvicorn est désactivé dans ce mode car il ne conserve pas le descripteur.

## Impact
Le mode habituel reste inchangé. Aucun contrat métier ni donnée persistante ne change.
