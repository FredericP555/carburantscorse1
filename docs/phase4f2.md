# Phase 4F.2 — signal C1 vers C2 (désactivé par défaut)

Après publication effective de la release partagée C1, un dispatch explicite du workflow conditionnel C2 retry-after-c1.yml peut transmettre le tag source à titre de traçabilité. C2 réconcilie la release courante, jamais une ancienne release imposée par un signal retardé. Le signal est indépendant de la réussite ultérieure de GitHub Pages C1. Il ne prouve pas l'achèvement de C2.

Activation uniquement après fusion de C2 et validation: secret C1 C2_DISPATCH_TOKEN (jeton finement limité au dépôt C2, Actions lecture/écriture, pas d'écriture Contents) et variable C1 C2_SYNC_ENABLED=true. Sans variable vraie, le pas ne s'exécute pas. Sans jeton ou en cas d'erreur, avertissement non bloquant, aucune nouvelle tentative POST, Cloudflare conserve tous ses créneaux. Désactivation: retirer la variable ou la mettre à false. Le secret n'est jamais affiché ni transmis aux PR. Les tests simulent exclusivement les appels gh, sans requête de dispatch réelle. Le jeton, ses droits et l'activation réelle devront être vérifiés séparément lors de 4F.3.

Aucun changement des données, du collecteur UFIP, de C3, des horaires Cloudflare, du mensuel ou des moteurs de calcul.
