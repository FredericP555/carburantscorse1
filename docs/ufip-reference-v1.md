# Référentiel UFIP v1 — phase 3, fonctionnement parallèle

La branche de données `ufip-reference-v1` est indépendante de `main` et des releases `a4c-v2-shared-*`. Chaque commit constitue une version immuable (consommer par SHA). Elle ne contient que les deux CSV et le manifeste `ufip-reference.json`. Aucun consommateur de production n'est modifié dans cette phase.

- Initialisation à partir de la dernière release C1 validée : téléchargement des deux CSV et du manifeste, contrôle SHA-256, contrat UFIP, calibration Corse et dates d'ancrage Corse/BdR, reconstruction de la série calendaire avec contrôle des indicateurs observed/carried.
- Les observations depuis le 1er janvier 2026 sont conservées même après changement d'année. Aucune valeur historique déjà acceptée ne peut être retirée ou modifiée par ce workflow. Une révision officielle exige un audit séparé. Les dates historiquement manquantes peuvent être complétées. À partir de 2027, les releases C1 commencent au 1er avril 2026 : le mode seed conserve le préfixe antérieur de la référence, contrôle toutes les observations communes et régénère le calendrier complet. Une référence initiale tronquée est refusée.
- Le calendrier est celui du snapshot ; sa dernière date n'est pas la date de dernière observation. Les consommateurs devront le reconstruire à leur propre date de calcul en conservant la distinction observation/prolongation. Aucun changement de R2.
- Pas de collecte planifiée ni de déclenchement C1/C2/C3 dans cette phase : éviter un nouveau téléchargement redondant.
- Le premier push main initialise la branche, sans requête UFIP. Les pushes suivants ne font rien si la branche existe. Le workflow manuel `seed` peut synchroniser une nouvelle release C1 validée ; `live` est une collecte explicite réservée à main, avec 4 tentatives espacées (30/60/90 s). En cas d'échec, la dernière référence reste inchangée. Aucun nouveau commit sans observations nouvelles.
- Les PR ne publient jamais. Le candidat validé est transféré à un job séparé, contrôlé de nouveau, puis poussé sans force sur la seule branche de référence. Aucun changement aux releases C1, Pages, données, workflows de production ou dépôts C2/C3.
- Phase 4 : consommateur C3 et audit de non-régression ; la suppression des téléchargements actuels et la planification de la collecte unique seront traitées explicitement après validation. Phase 5 : import Excel permanent. La procédure exceptionnelle de décembre reste inchangée pour l'instant.

Vérification locale : `PYTHONPATH=.:scripts python scripts/ufip_reference.py verify --out <dossier>`.
