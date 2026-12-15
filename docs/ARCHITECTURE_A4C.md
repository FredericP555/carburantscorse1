# Observatoire A4C — Architecture, historique et exploitation

**Version documentaire : 15 décembre 2026**  
**Statut : documentation technique transversale de référence.** Code des phases 4D, 4E et 4F fusionné ; configuration de la synchronisation directe déclarée activée par l'administrateur. Validation opérationnelle 4F.3 attendue le 21 décembre 2026. Ce document ne constitue pas un reçu de production.

## 1. Objet et principes

L'Observatoire du collectif Agissons contre la cherté des carburants en Corse (A4C) repose sur trois dépôts autonomes et coordonnés. Cette documentation explique leur articulation, les raisons des décisions techniques, les mécanismes de secours et la manière de vérifier le fonctionnement réel. Elle ne remplace pas les contrats méthodologiques, les tests ni les README propres à chaque dépôt.

Principes non négociables :

- Préserver les données historiques publiées et les contrats de calcul append-only ; aucune correction rétroactive silencieuse.
- Distinguer une observation réelle d'une valeur prolongée, une requête de lancement acceptée d'un traitement achevé, et un traitement achevé d'une publication effectivement vérifiée.
- Centraliser la collecte UFIP automatique normale ; ne pas multiplier les accès à la source pour alimenter plusieurs consommateurs.
- Ne pas confondre absence normale de nouvelle cotation, incident technique et anomalie sémantique ou d'intégrité.
- Maintenir les déclenchements Cloudflare, retenus notamment après des retards constatés sur les programmations natives GitHub. Les secours restent indépendants.
- Ne pas publier de secrets ; limiter les autorisations ; conserver les preuves d'audit au-delà de leur expiration si une reproduction durable est nécessaire.

## 2. Rôle des dépôts

| Composant | Fonction | Rythme |
|---|---|---|
| [C1 — carburantscorse1](https://github.com/FredericP555/carburantscorse1) | Comparaison Corse–régions ; collecte du stock officiel et d'UFIP ; référence UFIP et release partagée C1→C2 | Hebdomadaire et relances |
| [C2 — carburantscorse2](https://github.com/FredericP555/carburantscorse2) | Comparaison Corse–Bouches-du-Rhône ; écarts HT, marges apparentes gazole, résumé public ; génération mensuelle expérimentale | Hebdomadaire, synchronisation C1, relances et dry-run mensuel |
| [C3 — carburantscorse3](https://github.com/FredericP555/carburantscorse3) | Suivi quotidien depuis le 1er octobre 2026 ; collectes officielles et moteurs locaux ; lecture du référentiel UFIP C1 | Quotidien |

C3 ne dépend pas de la réussite de la production hebdomadaire C1 ou C2 : il dépend, en mode normal, du référentiel UFIP publié séparément. Il ne modifie pas C1 ni C2. C2 utilise une release partagée validée de C1, et non le référentiel seul : les prix officiels, événements, registres et cotations de cette release forment un contrat cohérent.

```mermaid
flowchart TD
  U[UFIP Rotterdam] --> C[Collecteur central C1]
  C --> R[Branche UFIP de référence]
  R --> D[Production quotidienne C3]
  R --> W[Production hebdomadaire C1]
  O[Stock officiel prix-carburants] --> W
  O --> D
  W --> S[Release C1 validée]
  S --> G[Réconciliation C2]
  G --> P[Production C2 si nécessaire]
  P --> V[Vérification publique C2]
  V --> M[Dry-run mensuel sous conditions]
  F[Cloudflare C1-C2] --> W
  F --> G
  F --> P
  H[Cloudflare C3] --> D
```

## 3. Horaires de déclenchement et secours

Tous les horaires ci-dessous sont en **Europe/Paris**, été comme hiver. Un horaire est une demande de lancement, non une garantie de disponibilité d'un runner GitHub. Les créneaux sont ceux de la configuration Cloudflare précédemment auditée ; une évolution du Worker doit être documentée séparément.

| Jour / heure | C1 | C2 | C3 |
|---|---|---|---|
| Lundi 07:07 | `update-weekly.yml` | — | — |
| Tous les jours 07:37 | — | — | `update-daily.yml` |
| Lundi 08:07 | — | `update-weekly.yml` | — |
| Lundi 11:17 / 14:17 / 17:17 / 20:17 | `retry-ufip.yml` | — | — |
| Lundi 11:47 / 14:47 / 17:47 / 20:47 | — | `retry-after-c1.yml` | — |
| Mardi 07:17 | `retry-ufip.yml` | — | — |
| Mardi 07:47 | — | `retry-after-c1.yml` | — |
| Tous les jours 10:37 / 14:37 | — | — | Rattrapage si nécessaire |

En plus, après une release C1 publiée, le signal facultatif 4F sollicite immédiatement `retry-after-c1.yml` dans C2. Il ne supprime aucun créneau ci-dessus.

- Worker C1/C2 : `a4c-scheduler`, expression `7,17,47 * * * *`, sélection interne des horaires Paris.
- Worker C3 : `a4c-c3-scheduler`, expression `37 * * * *`, sélection interne des trois créneaux quotidiens ; voir [AUTOMATISATION.md de C3](https://github.com/FredericP555/carburantscorse3/blob/main/AUTOMATISATION.md).
- Watchdogs GitHub C1/C2 : secours en cas d'absence de production ou de publication attendue ; contrôle par semaine civile depuis 4E, non par simple date du jour.
- C3 : vérification de secours de la publication Pages à la minute 53 de chaque heure ; ce mécanisme ne collecte pas de prix.
- Mensuel : créneaux Cloudflare mardi 12:17/14:17/17:17/20:17, mercredi 07:17/12:17/17:17, jeudi 07:17. Voir §8.

## 4. Référentiel UFIP (phases 3, 4A, 4E)

### 4.1 Contrat de données

Branche dédiée `ufip-reference-v1` de C1 :

- `rotterdam_gazole_observed.csv` : observations acceptées ; historique depuis le 1er janvier 2026.
- `rotterdam_gazole_daily.csv` : série calendaire avec distinction observation/prolongation.
- `ufip-reference.json` : manifeste, provenance, SHA-256, bornes temporelles et contrat de source.

Source : UFIP/Énergies et Mobilités, Thomson-Reuters, EUR/L, moyenne mobile sur cinq jours. Chaque commit de référence est immuable et identifié par son SHA. Un export pour une production reconstruit son calendrier propre. La dernière observation effective n'est pas nécessairement la date de fin du calendrier. Les ancrages R2 sont vérifiés.

La référence accepte de nouvelles observations et le comblement d'observations historiquement absentes, mais refuse une perte ou une modification de valeurs déjà validées. Une révision officielle nécessite un audit distinct. La publication sur la branche dédiée vérifie le parent et n'utilise pas de push forcé.

### 4.2 Flux actuel (4E)

Le collecteur `scripts/ufip_reference_cycle.py` est appelé par `update-weekly.yml` et `retry-ufip.yml`. Il valide le référentiel antérieur, collecte UFIP lorsque nécessaire, vérifie le contrat et l'historique, publie la référence seulement en cas d'observations admises, relit la version effectivement publiée et exporte les fichiers de production. Les relances peuvent transmettre un handoff scellé (empreintes, identité du run, fraîcheur et provenance) à C1 sans nouveau téléchargement UFIP.

Le déclenchement `workflow_run` de 4A n'est plus utilisé. Le workflow `ufip-reference.yml` reste disponible manuellement (seed/live) ; ne pas réactiver les déclencheurs historiques sans nouvel audit. Les PR utilisent le mode export en lecture seule et ne collectent pas UFIP en production.

### 4.3 Continuité technique

| Événement | Réponse |
|---|---|
| Source valide sans nouvelle observation | Export de la dernière référence ; `no_new_observations`, pas d'incident technique |
| Nouvelle observation valide | Publication d'une nouvelle référence et production selon les critères existants |
| Quatre tentatives infructueuses exclusivement techniques | Réutilisation du référentiel validé si la dernière observation est à 10 jours au plus de la veille UTC de production ; avertissement `UFIP technical fallback`, `collection_status=technical_fallback` |
| Erreur sémantique, révision historique ou référence incohérente | Blocage explicite ; pas de contournement par un fallback |
| Référence trop ancienne | Refus de la continuité technique |
| Production de la semaine manquée | La relance vérifie la présence de la release du cycle et peut récupérer la production sans nouvelle cotation |

Les erreurs techniques admissibles sont bornées : timeout, connexion hors TLS, HTTP 429/5xx, erreurs de formulaire/section précisément identifiées par le code. Une erreur inconnue n'est pas assimilée à une panne bénigne. Les délais internes sont 30/60/90 secondes entre quatre tentatives. Une référence inchangée n'est pas une nouvelle observation. Les marges hebdomadaires restent soumises aux critères de complétude effective.

## 5. C3 : lecture indépendante (4D)

Le mode par défaut lit la référence C1 par commit, vérifie le manifeste, les SHA-256, la série, les ancrages et l'historique. Il n'interroge pas directement UFIP. En cas d'indisponibilité technique reconnue, le cache C3 validé peut servir de secours dans la limite de 10 jours relativement à la date cible. Les incohérences ne sont pas masquées. Les prix officiels continuent à être collectés par C3 ; les règles R2 et le moteur local restent inchangés.

Le workflow quotidien exige `apply=true` et `C3_DAILY_ENABLED=true` pour publier. Il génère un candidat, exécute les contrôles, puis enregistre et déploie les résultats. `data/current.json > end` indique la dernière date effectivement disponible. Le manifeste public `site-manifest.json` permet de vérifier le contenu réellement servi.

Retour contrôlé : `C3_UFIP_SOURCE=direct` permet de reprendre le mode direct lors des prochains déclenchements. Retirer cette variable ou utiliser `reference` rétablit le mode de référence. Une exécution manuelle peut sélectionner `ufip_source=direct` ou `reference`. Ne pas supprimer le cache ni réécrire les données historiques. Voir [le contrat 4D](https://github.com/FredericP555/carburantscorse3/blob/main/docs/ufip-reference-production.md).

## 6. Synchronisation C1 → C2 (4F)

### 6.1 Signal explicite et protection

Après création effective de la release partagée, C1 exécute, si `C2_SYNC_ENABLED=true`, l'étape `Notify C2 of validated C1 release`. Le script `scripts/notify_c2.py` sollicite le workflow conditionnel C2 `retry-after-c1.yml`, branche `main`, avec l'entrée `source_release` (tag source à des fins de traçabilité).

La réponse « accepted » signifie seulement que la demande a été acceptée. C2 doit encore exécuter son workflow, consommer la release adéquate et prouver sa publication. Un échec du signal est non bloquant pour C1. Pas de nouvelle tentative automatique du POST lorsque son acceptation est incertaine ; Cloudflare reste le secours.

### 6.2 Réconciliation et anti-doublon

Le signal n'impose pas de traiter une ancienne release : C2 choisit la dernière release valide. Le nouveau contrôle `scripts/c2_dispatch_gate.py` intervient après le verrou `c2-main-writers` et la récupération de la branche courante, avant les calculs.

| Décision | Condition |
|---|---|
| `full-update` | Release nouvelle ou provenance locale incohérente ; candidat épinglé, contrôles normaux |
| `none` | Aucune release du cycle ou contenu courant prouvé par reçu métier et fichiers publics |
| `repair-publication` | Contenu C2 déjà courant, preuve Pages absente ou invalide ; uniquement vérification et, si nécessaire, reconstruction Pages |
| `wait` | Vérification métier déjà active pour un contenu courant |

`force_rebuild=true` permet un recalcul manuel explicite de la dernière release valide sans supprimer les validations métier, notamment de fraîcheur. Ce n'est pas un mode de fonctionnement automatique. La concurrence sérialise les écritures ; GitHub peut remplacer une exécution en attente dans un groupe, ce qui justifie aussi les secours Cloudflare. Les tests de concurrence ont simulé les décisions successives ; l'exécution réelle du double déclenchement reste à auditer le 21 décembre.

### 6.3 Configuration et secrets

| Élément | Emplacement | Rôle |
|---|---|---|
| `C2_DISPATCH_TOKEN` | Secret Actions de C1 | Jeton finement limité à C2, Actions read/write et Metadata read-only ; pas de droit Contents direct |
| `C2_SYNC_ENABLED` | Variable Actions de C1 | `true` active le signal ; `false` ou absence le désactive |
| `GH_DISPATCH_TOKEN` | Secret Cloudflare C1/C2 | Déclenchements de secours habituels |
| `C3_GH_DISPATCH_TOKEN` | Secret Cloudflare C3 | Déclenchements C3 |
| `C3_DAILY_ENABLED`, `C3_UFIP_SOURCE` | Variables Actions C3 | Autorisation de publication et choix de la source |

Le jeton C1→C2 a été créé et son secret ajouté le 15 décembre 2026 ; son expiration affichée est le **15 mars 2027**. La variable a été activée par l'administrateur. La valeur du jeton ne doit jamais être conservée dans ce document, Git, une capture ou un journal. Les droits Actions permettent d'agir sur les workflows du dépôt C2 : ce jeton demeure sensible même sans droit Contents direct. Prévoir son renouvellement avant expiration et revalider la liaison. En cas d'échec, révoquer/remplacer le jeton si nécessaire ; `C2_SYNC_ENABLED=false` désactive le signal sans supprimer la protection anti-doublon C2 ni les déclenchements Cloudflare.

## 7. Intégrité métier et publication

- Les workflows produisent un candidat avant promotion ; protection de l'historique, contrôles de sources, provenance et règles métier (dont R2) demeurent obligatoires.
- C1 publie les releases `a4c-v2-shared-*` contenant le stock officiel normalisé, les événements officiels, le manifeste, les CSV UFIP et le registre corse. C2 épingle le tag, contrôle le contrat et les empreintes, puis publie ensemble les données, le registre BdR et `homepage-summary.json` si nécessaire.
- La vérification métier C2 compare les fichiers locaux et les deux fichiers effectivement servis par Pages, leur provenance commune et leurs SHA-256. Un reçu `c2-business-success-receipt` n'est valable que tant qu'il correspond au contenu courant. Un workflow vert seul ne suffit pas.
- Les règles de fiabilité, de ruptures/fermetures, de fraîcheur des déclarations, de bouclier et de R2 sont propres aux contrats documentés de chaque moteur. Elles ne sont pas modifiées par 4E/4F. Se référer aux README et au code versionné plutôt qu'à des chiffres recopiés dans un document d'orchestration.
- Les artefacts de production et reçus sont généralement conservés 90 jours ; les PR ont leurs propres durées de rétention. Conserver les preuves essentielles dans un stockage pérenne séparé, sans secrets. Les métadonnées de production et les audit logs doivent permettre de distinguer date du stock, date de calcul, date d'observation UFIP et date de publication.

## 8. Bilan mensuel territorial

Le workflow C2 `monthly-territorial-dry-run.yml` est distinct des productions hebdomadaires et dispose du groupe `monthly-territorial-readonly`. Sans mois explicite, il cible le dernier mois civil terminé. Un artifact mensuel non expiré provenant d'une exécution réussie du workflow sur `main` empêche un doublon automatique. Un mois explicite permet un backfill manuel et ne dispense pas des gardes métier. Le workflow demeure un **dry-run** : il ne constitue pas une publication publique mensuelle.

Preuve : [run du 15 décembre 2026](https://github.com/FredericP555/carburantscorse2/actions/runs/49549033849), cible novembre 2026 ; le job de génération est ignoré car un dry-run valide existe déjà. Voir aussi la [spécification mensuelle](https://github.com/FredericP555/carburantscorse2/blob/main/docs/monthly-territorial-spec.md). Aucun changement du mensuel en 4E/4F.

## 9. Journal des phases et décisions

| Phase | Objet et résultat | Référence |
|---|---|---|
| 3 | Référentiel UFIP indépendant, versionné et vérifié | [C1 PR 65](https://github.com/FredericP555/carburantscorse1/pull/65) |
| 4A | Alimentation parallèle depuis une release C1 ; événement `workflow_run` ensuite abandonné après absence de déclenchement constatée | [C1 PR 66](https://github.com/FredericP555/carburantscorse1/pull/66) |
| 4B | Essai isolé de lecture du référentiel par C3 | [Run expérimental](https://github.com/FredericP555/carburantscorse3/actions/runs/49418826498) |
| 4C | Comparaison des preuves production/essai, sans changement des décisions historiques | Comparaison des artifacts des runs [49228480886](https://github.com/FredericP555/carburantscorse3/actions/runs/49228480886) et [49418826498](https://github.com/FredericP555/carburantscorse3/actions/runs/49418826498) ; 1 509 963 décisions identiques selon audit antérieur |
| 4D | C3 bascule en lecture du référentiel C1 avec cache borné ; première production réelle le 15 décembre | [C3 PR 1](https://github.com/FredericP555/carburantscorse3/pull/1), [run quotidien](https://github.com/FredericP555/carburantscorse3/actions/runs/49480821116) |
| 4E | Collecte centralisée avant calcul C1, handoff, watchdogs par cycle hebdomadaire | [C1 PR 67](https://github.com/FredericP555/carburantscorse1/pull/67), [C2 PR 84](https://github.com/FredericP555/carburantscorse2/pull/84) |
| 4E complément | Continuité technique bornée, reçu et récupération de la production | [C1 PR 68](https://github.com/FredericP555/carburantscorse1/pull/68) |
| 4F.1 | Audit en lecture seule ; protection C2 insuffisante pour dispatch direct ; vérification de la réconciliation existante | [Run C2 de relance 49482209157](https://github.com/FredericP555/carburantscorse2/actions/runs/49482209157) |
| 4F.2 | Expérience C2 sous verrou et signal C1 facultatif | [C2 PR 85](https://github.com/FredericP555/carburantscorse2/pull/85), [C1 PR 69](https://github.com/FredericP555/carburantscorse1/pull/69) |
| 4F.3 | Fusion C2 puis C1, configuration de l'autorisation et activation déclarée le 15 décembre ; audit opérationnel restant | §10 et §11 |
| 5 | Import Excel permanent, contrôlé et traçable des cotations si besoin | À étudier ; non installé par ces phases |

Contexte incident : le 14 décembre 2026, une récupération UFIP avait été suivie d'un nouvel accès source défaillant ; le handoff scellé de [C1 PR 63](https://github.com/FredericP555/carburantscorse1/pull/63) et la correction Excel ponctuelle de [C1 PR 64](https://github.com/FredericP555/carburantscorse1/pull/64) ont précédé la centralisation. La correction ponctuelle n'est pas une procédure d'import permanente.

## 10. État de référence au 15 décembre 2026

| Composant | Commit de production observé lors de la préparation |
|---|---|
| C1 | `fb1af0412a69baf97d08d33d425cb5414ba6629f` |
| C2 | `c7286ef27e82a6381f742423e9019d38eeb9f9de` |
| C3 | `71fb2d58b9a60c6455085953849699161e73aff4` |

Les commits sont un repère daté, pas des versions à épingler pour les prochaines productions.

Preuves 4F :

- [CI C1 49529053081](https://github.com/FredericP555/carburantscorse1/actions/runs/49529053081) : 174 tests unitaires, 46 590 lignes journalières protégées, zéro réécriture, zéro ajout journalier dans ce test, contrat C1→C2 validé.
- [CI C2 49528911496](https://github.com/FredericP555/carburantscorse2/actions/runs/49528911496) : 236 tests, 12 914 lignes protégées, zéro réécriture. La réconciliation en lecture seule a répondu `none` avec preuve de publication courante.
- [Autotest C2 après fusion 49560921148](https://github.com/FredericP555/carburantscorse2/actions/runs/49560921148) : succès, mode dry-run, production et réparation ignorées.
- Pages après fusion : [C1 49560967938](https://github.com/FredericP555/carburantscorse1/actions/runs/49560967938) et [C2 49560919716](https://github.com/FredericP555/carburantscorse2/actions/runs/49560919716) réussis. Ces déploiements ne prouvent pas la nouvelle liaison de production.
- Dernière release C1 examinée : `a4c-v2-shared-20261215T052133Z-49469636091`, consommée par C2 ; [reçu métier C2](https://github.com/FredericP555/carburantscorse2/actions/runs/49473432253). Référence UFIP observée lors des contrôles de phase : 247 observations, dernière date 11 décembre 2026, commit `5417a5eabc701fa5ba4940a020a9bf77d397ae82`.

La première production quotidienne C3 après 4D est distincte de la validation de la nouvelle chaîne complète. Les tests PR et la preuve de réconciliation du 15 décembre ne démontrent pas l'acceptation du nouveau jeton en production.

## 11. Audit opérationnel du lundi 21 décembre 2026

Audit exceptionnel demandé vers 09:30 Paris, distinct du rapport hebdomadaire de 09:00. Lecture seule : aucun workflow lancé, aucune donnée ou configuration modifiée. À compléter après exécution réelle, avec liens, horaires, logs et empreintes. Ne pas considérer les cases non cochées comme des anomalies avérées.

- [ ] C1 : demande de lancement vers 07:07, run réel sur main, collecte/référence, publication d'une release cohérente, preuve Pages.
- [ ] Signal direct : étape `Notify C2 of validated C1 release`, log accepté ou erreur exacte, tag transmis, run C2 correspondant.
- [ ] C2 : preuve de consommation de la release, décision du contrôle sous verrou, publication vérifiée des deux fichiers, reçu métier et SHA-256.
- [ ] Créneau Cloudflare 08:07 : pas de recalcul redondant de la même release ; un run de contrôle seul n'est pas une production redondante.
- [ ] C3 : cible du 20 décembre, source de référence, fraîcheur, contrôles R2, historique, publication.
- [ ] Mensuel, watchdogs, secours et exclusions : intégrité des preuves réellement disponibles.
- [ ] Relances ultérieures : dès nouvelles cotations UFIP, vérifier leur intégration et propagation de C1 vers C2 ; observer leur utilisation par C3 à sa prochaine collecte pertinente.

Lundi matin, une référence s'arrêtant au vendredi de la semaine précédente peut être normale. Ne pas déclarer une panne du seul fait de l'absence de nouvelles observations. Distinguer validation du signal et validation de la propagation des cotations nouvellement publiées. Noter les éléments non démontrés et leur cause exacte. Les logs internes Cloudflare ne sont pas accessibles via les preuves GitHub seules.

## 12. Exploitation et réponse aux incidents

| Symptôme | Vérification prioritaire / mesure prudente |
|---|---|
| C1 non lancé | Examiner runs/acteurs/heures et état Cloudflare ; watchdog de secours, puis absence de release du cycle |
| UFIP en retard | Date de dernière observation, statut du reçu, prochains créneaux ; ne pas assimiler à une panne |
| UFIP technique après tentatives | Avertissement/reçu `technical_fallback`, fraîcheur, état réel C1 et C2, prochains créneaux |
| Intégrité UFIP en échec | Préserver le dernier état valide ; examiner les observations/ancres/empreintes ; aucune révision improvisée |
| C2 non synchronisé | Vérifier le signal C1, run correspondant et tag ; conserver Cloudflare ; contrôler jeton et variable sans révéler le secret |
| C2 données courantes mais Pages obsolètes | Utiliser le mécanisme de réparation de publication ; ne pas recalculer si inutile |
| C3 retardé | Date cible/fin réelle, exécution et référence/cache ; distinguer collecte de déploiement |
| Mensuel absent | Mois cible, readiness, artifact réussi non expiré, cohérence des preuves ; pas de publication forcée |

Surveillance ChatGPT demandée : rapport hebdomadaire, alerte conditionnelle UFIP et audit exceptionnel 4F. L'alerte doit distinguer une panne persistante et un simple retard normal, sans notifications répétitives. Le statut de l'alerte n'a pas pu être revérifié administrativement lors du contrôle précédent : vérifier son activation et son comportement dans l'interface des tâches. Une automatisation ChatGPT ne remplace pas les garanties de production GitHub/Cloudflare.

## 13. Documentation à conserver et politique de mise à jour

Documents sources :

- C1 : [README](https://github.com/FredericP555/carburantscorse1/blob/main/README.md), [référentiel v1 (historique 3/4A)](https://github.com/FredericP555/carburantscorse1/blob/main/docs/ufip-reference-v1.md), [collecte 4E](https://github.com/FredericP555/carburantscorse1/blob/main/docs/ufip-reference-phase4e.md), [signal 4F.2](https://github.com/FredericP555/carburantscorse1/blob/main/docs/phase4f2.md).
- C2 : [README](https://github.com/FredericP555/carburantscorse2/blob/main/README.md), [architecture](https://github.com/FredericP555/carburantscorse2/blob/main/docs/architecture.md), [réconciliation 4F.2](https://github.com/FredericP555/carburantscorse2/blob/main/docs/phase4f2.md).
- C3 : [README](https://github.com/FredericP555/carburantscorse3/blob/main/README.md), [automatisation](https://github.com/FredericP555/carburantscorse3/blob/main/AUTOMATISATION.md), [référence 4D](https://github.com/FredericP555/carburantscorse3/blob/main/docs/ufip-reference-production.md).

Certains documents historiques décrivent des états révolus (déclenchement 4A, mode UFIP direct C3, phase 4F.2 avant fusion, intégration mensuelle inerte). Les conserver comme traces des décisions, en signalant leur statut ; ne pas appliquer une ancienne instruction à la production actuelle sans contrôler le code et l'état réel.

Gestion documentaire : cette synthèse canonique est hébergée dans C1 à `docs/ARCHITECTURE_A4C.md` ; les README des trois dépôts y renvoient sans remplacer leur contenu méthodologique. Après chaque évolution, consigner le motif, les PR, les changements de configuration, les tests et la validation réelle, les effets sur les autres composants, les procédures de retour et les points restant ouverts. Les secrets ne font jamais partie des pièces documentaires.
