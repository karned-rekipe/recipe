# Simulation de portabilité

Le rapport de simulation comprend `planned.create`, `planned.update` et `planned.unchanged` : les deux premiers sont des changements possibles en cas de fusion. `target_state_sha256` représente l'état cible lu lors de l'analyse et permet à l'orchestrateur de détecter un changement avant application. La simulation ne modifie aucune donnée ; les chiffres sont des estimations liées à cet état, pas une transaction inter-domaines.

Recipe vérifie que les groupes et rayons des ingrédients, ainsi que les
ingrédients, équipements, tags et sous-recettes référencés par les recettes,
existent dans le fichier ou dans le tenant cible. Un cycle de sous-recettes ou
une référence absente interrompt la simulation avant toute écriture. À
l'application, les éléments du catalogue précèdent les recettes et les enfants
précèdent leurs parents ; les références sont relues à la fin. Le fichier reçu
est réutilisé sans conserver tous les documents en mémoire. Les références
appartenant à d'autres domaines, notamment fournisseurs et médias, ne sont pas
couvertes par cette vérification locale.

La stratégie interne de foyer vide accepte aussi un sous-ensemble déjà importé
si tous les objets présents sont identiques au fichier validé. Tout objet
supplémentaire ou différent interrompt l'application avant écriture. Cette
reprise n'est pas une transaction inter-domaines et la stratégie reste
désactivée par l'orchestrateur tant que le parcours complet n'est pas prêt.

Pour préparer un import dans un foyer neuf ou la reprise d’une opération, `target_counts` indique les objets présents et `empty_import_ready` précise si leur contenu permet cette stratégie. Ce résultat est un instantané : il doit être revérifié avant écriture. Les réglages uniques du planning peuvent être remplacés ; les médias déjà présents doivent également avoir leurs fichiers intègres.

Les substitutions enregistrées dans les profils d’ingrédients sont des références au catalogue : la simulation refuse une référence absente de l’archive et du foyer cible. Les substitutions réciproques sont autorisées et relues après import.

La réception supprime ses fichiers temporaires si le transfert échoue ou si la tâche est annulée. Une interruption brutale du processus nécessite une politique de nettoyage du stockage temporaire distincte.

Pour les volumes importants, `collision_count` contient le nombre exact de
collisions et `collisions` présente au plus les 100 premières ;
`collisions_truncated` indique si d'autres éléments existent. Le contrôle de
l'état cible reste calculé sur l'ensemble des objets, même non affichés.
