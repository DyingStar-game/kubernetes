# Rapport d'écarts preprod → prod

`env_drift.py` montre ce qui diffère entre la preprod et la prod. Il génère chaque Application Argo CD des deux environnements, puis compare les manifests produits :
- preprod : `argocd/preprod/**`, branche `develop` (ou `main` tant que `develop` n'existe pas) ;
- prod : `argocd/prod/**` **telle qu'elle sera après la promotion**, c'est-à-dire avec `main` lu dans `develop`.

Une modification commune (template du chart, `values.yaml`) mergée dans `develop` n'est donc pas un écart : elle partira en prod avec la promotion. Le rapport la liste à part, dans la section 6, en comparant la prod rendue depuis `main` (ce qui tourne) à la prod rendue depuis `develop`.

**Le but est de ne rien oublier.** Une modification faite en preprod seulement (`values-preprod.yaml`, `argocd/preprod/`) et pas encore reportée en prod reste visible dans le rapport, même des mois plus tard, jusqu'à ce qu'on la reporte ou qu'on la déclare comme voulue. Une modification commune pas encore promue reste visible dans la section 6.

## Lancer

Pré-requis : `python3` avec PyYAML, `helm` 3 et `git`. Les charts et dépôts externes sont mis en cache dans `~/.cache/env-drift`.

```bash
python3 -I scripts/env-drift/env_drift.py                          # tout, Markdown sur stdout
python3 -I scripts/env-drift/env_drift.py --only keycloak          # un seul composant (nom côté prod)
python3 -I scripts/env-drift/env_drift.py --override develop=WORKTREE
#   preprod lue dans l'arbre de travail courant (avant de pousser une modif)
```

Code de sortie :

| Code | Signification |
| --- | --- |
| 0 | aucun écart non déclaré |
| 1 | au moins un écart non déclaré, ou un composant impossible à générer |
| 2 | erreur |

Les PR sont vérifiées par `.github/workflows/env-drift.yaml`, qui commente chaque PR. Le même workflow tient à jour, chaque lundi, l'issue « Écarts preprod → prod en attente » (label `env-drift`).

## Lire le rapport

1. **Écarts non déclarés.** Une modif est à reporter de l'autre côté, ou c'est un écart voulu qu'il faut déclarer (voir plus bas).
2. **Versions différentes.** Charts, sources externes et images. La preprod suit `develop`, la prod des tags de release.
3. **Présents d'un seul côté.** Par exemple les services du jeu, qui ne sont pas encore en prod.
4. **À reporter plus tard.** Ce qui est déclaré `todo` dans `rules.yaml` : connu, mais pas encore fait.
5. **Écarts voulus.** Ce qui est déclaré `why` (nombre par composant).
6. **Promotion en attente.** Les commits de `develop` qui ne sont pas encore dans `main`, et ce que la promotion changera en prod (rendu de `main` → rendu de `develop`). Ce ne sont pas des écarts. On y voit aussi les commits de `main` absents de `develop` (correctif de prod à reporter) : tant qu'ils ne sont pas reportés, la promotion semble annuler le correctif.

## Déclarer un écart (`rules.yaml`)

- **Convention de nommage** (`replace`). La preprod ajoute `-preprod` au premier label (`auth-preprod.` correspond à `auth.`). La racine `preprod.dyingstar-game.com` correspond à `dyingstar-game.com`, et le namespace `dyingstar-preprod` à `dyingstar-prod`. Le rendu preprod est réécrit avec ces règles avant la comparaison : un nom qui ne suit pas la convention apparaît donc comme un écart.
- **Noms d'Application différents** (`pairs`). La preprod est alors rendue sous le nom de release de la prod.
- **Composant d'un seul côté** (`only_preprod` / `only_prod`), avec la raison.
- **Écart dans un composant** (`apps.<nom prod>.ignore`) :

  ```yaml
  - resource: Middleware/*-allowlist           # Kind/nom (ou Kind/namespace/nom), seul * est joker
    path: spec.ipAllowList.sourceRange          # chemin tel qu'affiché dans le rapport
    why: "Pourquoi c'est voulu."                # ou bien todo: "Ce qu'il reste à faire."
  ```

  - `why` : l'écart est voulu, et il disparaît du rapport (il ne reste qu'un compteur).
  - `todo` : l'écart est connu mais doit être reporté plus tard. Il reste listé dans la section 4.
- **Même objet à deux endroits** (`apps.<nom>.move`) : on déplace un sous-arbre d'un côté avant de comparer. Par exemple, `pg-dump` est un initContainer en prod et un conteneur à la maison.

**Gardez les règles étroites.** Une règle trop large masque les vrais oublis. Exemple : ignorer `containers[*]` cacherait un changement de `KEEP_DAYS`.

## Limites

- Le rendu se fait avec `helm template --kube-version 1.34.0`. Les charts qui dépendent de l'état du cluster (`lookup`) peuvent différer de ce qu'Argo CD applique réellement.
- Les sources externes (opérateur Keycloak, CRD Gateway API…) ne sont comparées que par leur version. Leur contenu est identique à version égale.
