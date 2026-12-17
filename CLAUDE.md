# CLAUDE.md — dépôt `kubernetes` de DyingStar

Ce dépôt est déployé par Argo CD (GitOps). Ce qui est mergé est déployé. Le détail des règles est dans
[`docs/ENVIRONMENTS.md`](docs/ENVIRONMENTS.md).

## Branches et environnements

| Branche | Environnement | Cluster (kube-context) |
|---|---|---|
| `develop` | **preprod** (+ dev-shared) | `dyingstar` (maison) |
| `main` | **prod** | `dyingstar-prod` (Ikoula) |

Le dev local (k3d) suit la branche de travail du développeur, sans branche imposée.

- **Les PR visent `develop`.** Ne jamais pousser ni ouvrir de PR directement vers `main`, sauf pour un **correctif urgent de prod**. Ce correctif doit ensuite revenir dans `develop` : un workflow ouvre la PR `main` → `develop`.
- **Promotion vers la prod** : on merge la PR « Promotion vers la prod » (`develop` → `main`), avec **« Create a merge commit »** et jamais en squash ni en rebase. On ne promeut qu'après avoir validé en preprod. Pour ne promouvoir qu'une partie, on ouvre une PR vers `main` depuis une branche créée sur le bon commit de `develop`.
- Dans une Application Argo CD, `targetRevision` vaut **`develop` ou `main` en toutes lettres, jamais `HEAD`**. Le dev local fait exception : il lit `file:///mnt/local-repo.git`.

## Où faire une modification

- **Commun à tous les environnements** : dans la base (templates du chart, `values.yaml`).
- **Propre à un environnement** : dans `values-preprod.yaml` / `values-prod.yaml`, ou dans `argocd/<env>/`.
- **Chantier long** (plusieurs semaines en preprod) : derrière un **flag de values**. La valeur par défaut, dans `values.yaml`, garde le comportement actuel de la prod, et `values-preprod.yaml` active le flag. Pour passer en prod, on active ensuite le flag dans `values-prod.yaml`.
- **Ne jamais copier un dossier entier d'un environnement à l'autre.** Il faut factoriser : un chart et des values par environnement.
- Une modif qui ne concerne que la prod passe quand même par `develop`, où elle n'a aucun effet, puis par la promotion.

## Conventions

- **Noms** : la preprod ajoute `-preprod` au premier label (`auth.dyingstar-game.com` → `auth-preprod.dyingstar-game.com`, `admin.dyingstar-game.space` → `admin-preprod.dyingstar-game.space`). Exception pour la racine : `dyingstar-game.com` → `preprod.dyingstar-game.com`. Les namespaces sont `dyingstar-preprod` et `dyingstar-prod`.
- **Images** : en preprod, le tag `develop` ; en prod, un tag de release `vX.Y.Z` (ou `vX.Y.Z-alpha.N`), **jamais `develop` ni `latest`**. Pour passer une nouvelle version en prod, on change le tag dans une PR.
- **Filtres d'IP** (accès d'admin, supervision) : une route à protéger référence `admin-allowlist` ou `monitoring-allowlist` de son namespace (filtre `ExtensionRef`). Les listes sont définies une seule fois par cluster dans [`ip-allowlists/`](ip-allowlists/README.md). Si le namespace n'en a pas, on l'y ajoute. **On ne recopie jamais une liste d'IP dans un composant.**
- **Rapport d'écarts** : `scripts/env-drift/` compare ce qui tourne en preprod et en prod, et commente chaque PR.
  - Un écart **voulu** se déclare dans `scripts/env-drift/rules.yaml` (`why`).
  - Un écart **à reporter plus tard** se déclare en `todo`.
  - Un écart non déclaré est un oubli : on le reporte ou on le déclare, on ne l'ignore pas.
  - Commande en local : `python3 -I scripts/env-drift/env_drift.py --override develop=WORKTREE`.

## Règles du dépôt

- **Le dépôt est public : aucun secret dans git.** Les Secrets sont créés à la main (`kubectl create secret …`), comme indiqué dans les README des composants. On ne met pas non plus de valeur de secret dans une PR ou une issue.
- **Un composant par PR.** On vérifie avec `helm template` (diff du rendu avant/après) et un test rapide après le déploiement.
- Toujours préciser le contexte : `kubectl --context dyingstar` (maison) ou `--context dyingstar-prod`.
- Commits et descriptions de PR en anglais. Les commentaires et la doc en français restent en français.
