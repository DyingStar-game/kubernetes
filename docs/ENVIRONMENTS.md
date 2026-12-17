# Environnements : preprod, prod et promotion

Deux problèmes motivent ce document :
- les modifications de la preprod durent souvent des semaines, voire des mois ;
- un changement partagé (un chart, un `values.yaml`, une version d'opérateur) arrivait jusqu'ici dans les deux environnements en même temps.

Les règles ci-dessous font en sorte que **la prod ne reçoive que ce qui a été validé en preprod**, au moment où on le décide, et que **rien ne soit oublié** en route. `CLAUDE.md` en donne le résumé.

## Le modèle

| | Preprod | Prod |
|---|---|---|
| Branche suivie par Argo CD | `develop` | `main` |
| Applications | `argocd/preprod/**`, racine `argocd/root-preprod.yaml` | `argocd/prod/**`, racine `argocd/root-prod.yaml` |
| Cluster (kube-context) | `dyingstar` (maison) | `dyingstar-prod` (Ikoula) |
| Interface Argo CD (accès admin, `ip-allowlists/`) | https://argocd-preprod.dyingstar-game.space | https://argocd.dyingstar-game.space |
| Namespace du jeu | `dyingstar-preprod` | `dyingstar-prod` |
| Config | base commune + `values-preprod.yaml` | base commune + `values-prod.yaml` |
| Images | `develop` | tags de release `vX.Y.Z` (ou `vX.Y.Z-alpha.N`) |

Les autres environnements :
- **dev-shared** (Keycloak et sauvegardes de dev, sur le cluster maison) suit aussi `develop`, par `argocd/preprod/infra/*-dev-shared-app.yaml`.
- **dev local** (k3d) lit `file:///mnt/local-repo.git`, c'est-à-dire la branche que le développeur a extraite sur sa machine.

## Cycle d'une modification

```
branche de travail ──PR──▶ develop ──(Argo CD)──▶ preprod
                                │
                                └──PR « Promotion vers la prod »──▶ main ──(Argo CD)──▶ prod
```

1. **On ouvre la PR vers `develop`.** Le commentaire `env-drift` indique si elle crée un écart entre preprod et prod.
2. **Après le merge, Argo CD déploie en preprod.** On valide : santé des apps, smoke test, logs.
3. **Promotion.**
   - Un workflow (`.github/workflows/promotion-pr.yaml`) garde ouverte en permanence une PR `develop` → `main`, intitulée « Promotion vers la prod ».
   - Son onglet *Commits* est la liste de ce qui n'est pas encore en prod.
   - On la merge quand la preprod est validée, **avec « Create a merge commit »**.
     - Un squash ou un rebase recréerait les commits sur `main`. Les promotions suivantes les remontreraient, et le workflow ouvrirait une PR de retour inutile.
4. **Argo CD prod déploie.** On vérifie en prod.

### Promouvoir une partie seulement

Si `develop` contient des choses prêtes et d'autres pas encore, on promeut seulement les premières :

```bash
git fetch origin
git push origin <sha-de-develop>:refs/heads/promote/<sujet>   # commit jusqu'où promouvoir
gh pr create --base main --head promote/<sujet> --title "Promotion : <sujet>"
```

Une solution souvent plus simple : mettre la partie pas prête derrière un flag (voir plus bas). La promotion complète reste alors possible.

### Correctif urgent en prod

1. On ouvre une PR directement vers `main`.
2. On la merge, Argo CD prod déploie.
3. Le workflow de promotion ouvre automatiquement la PR de retour `main` → `develop`. On la merge pour que `develop`, et donc la preprod, ne perde pas le correctif.

## Où faire une modification

| Type de modification | Où |
|---|---|
| Commune à tous les environnements | la base : templates du chart, `values.yaml` |
| Propre à un environnement | `values-preprod.yaml` / `values-prod.yaml`, ou `argocd/<env>/` |
| Chantier long, à ne pas encore envoyer en prod | derrière un **flag** (voir ci-dessous) |
| Seulement pour la prod | quand même par `develop` (sans effet sur la preprod), puis par la promotion |

**On ne copie jamais un dossier entier d'un environnement à l'autre.** Deux copies divergent forcément. On factorise en un chart, avec des values par environnement.

### Flags pour les chantiers longs

```yaml
# values.yaml (base) : comportement actuel de la prod
newMatchmaking:
  enabled: false

# values-preprod.yaml : on teste en preprod
newMatchmaking:
  enabled: true
```

- La base (templates et `values.yaml`) peut être promue à tout moment : la prod garde `enabled: false`.
- Tant que `values-prod.yaml` n'active pas le flag, le rapport d'écarts le montre.
- Quand le chantier est validé, on active le flag dans `values-prod.yaml`, puis on le retire une fois devenu la norme.

## Conventions

- **Noms d'hôte** : la preprod ajoute `-preprod` au premier label.
  - `auth.dyingstar-game.com` → `auth-preprod.dyingstar-game.com`
  - `admin.dyingstar-game.space` → `admin-preprod.dyingstar-game.space`
  - racine : `dyingstar-game.com` → `preprod.dyingstar-game.com`
- **Namespaces** : `dyingstar-preprod` et `dyingstar-prod`.
- **Images** :
  - preprod : tag `develop`, reconstruit par le dépôt `services` ;
  - prod : tag de release `vX.Y.Z` (ou `vX.Y.Z-alpha.N`), construit à partir d'un tag git (par exemple `keycloak-v26.8.2` → `keycloak:v26.8.2`). Jamais `develop` ni `latest`.
  - Passer une version en prod = une PR qui change le tag dans `values-prod.yaml`, puis la promotion.
- **`targetRevision`** : `develop` ou `main` en toutes lettres, **jamais `HEAD`**. `HEAD` suit la branche par défaut du dépôt, qui est `develop` : une app de prod en `HEAD` suivrait donc la preprod.

## Rapport d'écarts

`scripts/env-drift/` génère chaque composant pour la preprod (`develop`) et pour la prod (`main`), puis compare les deux. Il tourne à trois moments :
- sur chaque PR, dans un commentaire qui dit si la PR ajoute ou résout des écarts ;
- chaque lundi, dans l'issue « Écarts preprod → prod en attente » (label `env-drift`) ;
- à la main : `python3 -I scripts/env-drift/env_drift.py --override develop=WORKTREE`.

Un écart non déclaré est soit une modif à reporter, soit un écart voulu à déclarer dans `rules.yaml` :
- `why` pour un écart voulu ;
- `todo` pour un écart à reporter plus tard, par exemple « étape 8 ».

Détails : [`scripts/env-drift/README.md`](../scripts/env-drift/README.md).

## Réglages GitHub (administrateur)

- **Branche par défaut : `develop`**, pour que les nouvelles PR la visent.
- **Protection de `main` et de `develop`** : PR obligatoire, pas de force-push, pas de suppression.
- **Settings → Actions → General → « Allow GitHub Actions to create and approve pull requests »** : à activer, sinon le workflow de promotion ne peut pas ouvrir ses PR.
