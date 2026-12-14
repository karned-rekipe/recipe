# Contraintes structurées de préparation

Recipe est propriétaire de la description d'une recette. Une étape peut donc publier `timing_constraints`, un contrat structuré destiné notamment au rétroplanning Meal Planner. Recipe valide ce contrat et Meal Planner en copie un snapshot versionné ; aucun calcul de planification n'est réalisé dans Recipe.

## Modèle

```json
{
  "key": "marinade",
  "label": "Mettre le bœuf à mariner",
  "kind": "marinating",
  "duration_type": "passive",
  "duration_minutes": 1440,
  "depends_on": [],
  "reminder_lead_minutes": 240,
  "scales_with_servings": false
}
```

- `key` est stable et unique dans toute la recette ;
- `kind` vaut `active`, `cooking`, `resting`, `marinating`, `soaking`, `thawing` ou `waiting` ;
- `duration_type` distingue le travail actif d'une attente passive ;
- `depends_on` référence d'autres clés de la même recette et forme un graphe orienté acyclique ;
- `reminder_lead_minutes` demande une tâche de rappel avant le début calculé ;
- `scales_with_servings` autorise explicitement une mise à l'échelle linéaire de la durée. Par défaut, une durée ne varie pas avec le nombre de portions.

La validation Recipe refuse les clés dupliquées, les dépendances inconnues, les auto-dépendances et les cycles. Les contraintes sont conservées lors des créations, lectures, modifications et projections de composants.

## Compatibilité des recettes existantes

L'adapter Recipe consommé par Meal Planner synthétise un graphe déterministe à partir des champs historiques `preparation_time`, `cooking_time` et `rest_time` uniquement lorsqu'une étape ne fournit aucune contrainte explicite. Chaque contrainte synthétisée porte `source: "legacy_duration"` dans le snapshot. Cette compatibilité évite de perdre les durées existantes tout en permettant de distinguer les données structurées des données déduites.

Le fallback ne cherche pas à deviner une marinade, un trempage, une décongélation, une dépendance métier ou une avance de rappel. Ces informations doivent être enregistrées explicitement dans Recipe.
