# Affectations catalogue d'ingrédients via MCP

Le MCP Recipe expose deux tools d'écriture ciblés. Ils modifient uniquement le
rayon et les fournisseurs d'un ingrédient, sans reconstruire les profils V5 :

- `patch_ingredient_catalog_assignment` pour une mutation unitaire ;
- `patch_ingredient_catalog_assignments_batch` pour une campagne validable et
  reprenable.

Le tool historique `update_ingredient` conserve sa sémantique PUT de
remplacement complet. Il ne doit pas servir à une mutation partielle.

## Préparation par l'agent client

Avant l'écriture, l'agent doit :

1. résoudre l'ingrédient avec `list_ingredients` ou `get_ingredient` ;
2. résoudre le rayon avec `list_ingredient_rayons` ;
3. résoudre les fournisseurs avec le MCP Shopping, propriétaire de ce
   catalogue ;
4. présenter ou valider la décision selon l'expérience cliente ;
5. transmettre les UUID et, si possible, la `version` lue ;
6. relire l'ingrédient avec `get_ingredient` après l'écriture.

Recipe ne fait aucun appel HTTP ou MCP implicite vers Shopping. Il valide la
forme des UUID fournisseurs, tandis que l'agent client doit en valider
l'existence auprès du domaine Shopping.

## Patch unitaire

Exemple de classement dans un rayon :

```json
{
  "ingredient_uuid": "01951234-5678-7abc-def0-123456789abc",
  "patch": {
    "rayon_uuid": "01951234-5678-7abc-def0-123456789abd"
  },
  "expected_version": 3
}
```

Exemple de retrait du fournisseur principal sans modifier les fournisseurs
secondaires :

```json
{
  "ingredient_uuid": "01951234-5678-7abc-def0-123456789abc",
  "patch": {
    "main_supplier_uuid": null
  },
  "expected_version": 3
}
```

Les trois sémantiques sont distinctes :

- champ omis : valeur persistante conservée ;
- `rayon_uuid: null` ou `main_supplier_uuid: null` : affectation retirée ;
- `secondary_supplier_uuids: []` : liste vidée explicitement.

Le tool requiert les scopes `recipes:read` et `recipes:write`. Une version
périmée est refusée sans écriture. MongoDB applique la comparaison de version
et le remplacement dans la même opération conditionnelle. La réponse contient
l'ingrédient hydraté, les champs effectivement modifiés et la nouvelle version.

## Campagnes et `dry_run`

Le tool de lot accepte de 1 à 500 opérations, chacune avec son UUID, son patch
et sa version attendue optionnelle. Un même ingrédient ne peut apparaître qu'une
fois dans le lot.

Avec `dry_run: true`, toutes les opérations sont validées et prévisualisées
sans mutation. Avant une écriture réelle, le service valide la totalité des
ingrédients, versions et rayons. Une erreur de validation annule le lot avant
la première écriture.

Le lot est explicitement **non atomique**. Une modification concurrente peut
survenir après la prévalidation : les éléments déjà écrits restent appliqués et
l'élément en conflit est signalé individuellement. La réponse fournit pour
chaque opération un statut (`preview`, `applied`, `unchanged`, `conflict`,
`not_found`, `invalid_reference`, `invalid`, `indeterminate` ou
`not_attempted`). Une écriture terminée porte `persistence: confirmed`, même si
l'hydratation de sa réponse échoue. Une erreur de stockage inattendue est
conservativement marquée `indeterminate` et arrête le traitement ; les éléments
suivants sont marqués `not_attempted`. Pour reprendre une campagne, le client
relit d'abord les éléments `indeterminate`, puis renvoie uniquement les échecs
et les éléments non tentés avec leur version courante ; il ne renvoie pas les
succès confirmés.

Séquence recommandée :

1. appeler le lot avec `dry_run: true` ;
2. faire valider la prévisualisation ;
3. rappeler le même lot avec `dry_run: false` ;
4. relire les succès ;
5. pour les conflits, relire et reconstruire un lot limité aux échecs.
