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
