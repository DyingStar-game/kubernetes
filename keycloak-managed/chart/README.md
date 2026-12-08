# Keycloak preprod et prod (chart commun)

Un seul chart pour les deux Keycloak gérés par l'opérateur upstream :

| | Preprod | Prod |
| --- | --- | --- |
| Application Argo CD | [`argocd/preprod/infra/keycloak-app.yaml`](../../argocd/preprod/infra/keycloak-app.yaml) (branche `develop`) | [`argocd/prod/infra/keycloak-app.yaml`](../../argocd/prod/infra/keycloak-app.yaml) (branche `main`) |
| Values | [`values-preprod.yaml`](values-preprod.yaml) | [`values-prod.yaml`](values-prod.yaml) |
| Issuer | `https://auth-preprod.dyingstar-game.com` | `https://auth.dyingstar-game.com` |
| Namespace | `dyingstar-preprod` (existant) | `dyingstar-prod` (créé par le chart) |

Les templates sont les manifestes d'avant le chart (00 à 10 ; le 09, filtres
d'IP, est remplacé par les Middlewares partagés de `ip-allowlists/`). Le
dev local (`keycloak-managed/dev/`) et dev-shared (chart `keycloak/`) ne sont
pas concernés.

## Ce qui change d'un environnement à l'autre

Tout le reste est commun : une modif d'un template part en preprod au merge
sur `develop`, puis en prod à la promotion (CLAUDE.md, docs/ENVIRONMENTS.md).

| Valeur | Rôle |
| --- | --- |
| `namespace` | Namespace du jeu (obligatoire) |
| `envSuffix` | `""` en prod, `"-preprod"` en preprod. Les noms publics en découlent (`templates/_helpers.tpl`) : `auth<suffix>.dyingstar-game.com` (issuer, route), `admin<suffix>.dyingstar-game.space` (panneau d'admin), racine `dyingstar-game.com` / `preprod.dyingstar-game.com` (launcher) |
| `createNamespace` | Crée le Namespace (`Prune=false,Delete=false`), en prod seulement |
| `realmDisplayName` | `DyingStar` / `DyingStar (preprod)` |
| `image.tag` | Tag de l'image custom, pour la CR **et** les jobs 07 et 08 (obligatoire) |
| `traefikPeers` | Sources Traefik des NetworkPolicies (10) : `namespaceSelector` à la maison, `ipBlock` des nœuds en prod (Traefik en réseau hôte) |
| `observabilityNamespace` | Namespace d'Alloy : `observability` à la maison, `k8s-monitoring` en prod |

Les filtres d'IP ne sont pas ici : `/admin` et `/realms/master` passent par
`admin-allowlist`, `/health*` par `monitoring-allowlist`, Middlewares partagés
du namespace, définis une fois par cluster dans
[`ip-allowlists/`](../../ip-allowlists/README.md).

Un nouvel écart voulu entre la preprod et la prod se fait par une valeur, jamais
par une copie de template. Il se déclare aussi dans
[`scripts/env-drift/rules.yaml`](../../scripts/env-drift/rules.yaml) (app
`keycloak`), sinon le rapport d'écarts le signale.

## Vérifier un rendu

```bash
helm template keycloak keycloak-managed/chart -f keycloak-managed/chart/values-preprod.yaml
helm template keycloak keycloak-managed/chart -f keycloak-managed/chart/values-prod.yaml
```

Sans fichier `values-<env>.yaml`, le rendu échoue (`namespace`, `image.tag`
obligatoires) : la prod ne peut pas hériter par erreur d'une valeur de preprod.

## Montée de version de l'image

1. Modifier l'image (`services/keycloak`) sur `develop` : la preprod suit le tag
   `develop`, reconstruit à chaque push.
2. Une fois validée, pousser un tag git `keycloak-vX.Y.Z` dans `services` : le
   workflow `build-prod-keycloak.yaml` construit
   `harbor.dyingstar-game.space/dyingstar/keycloak:vX.Y.Z`. Si l'image custom
   change sans nouvelle version upstream : suffixe, `keycloak-v26.8.2-2`.
3. PR sur `develop` qui change `image.tag` dans `values-prod.yaml` (une seule
   ligne : la CR et les deux jobs suivent), puis promotion. Si la version
   upstream change, monter l'opérateur (`targetRevision` des deux apps) et
   `appVersion` de `Chart.yaml` **dans la même PR**.

## Documentation détaillée

Rôle de chaque fichier, sync-waves, secrets hors bande, Discord, mappers,
`kc-admin-api`, supervision Zabbix : [`../preprod/README.md`](../preprod/README.md)
et [`../prod/README.md`](../prod/README.md), à fusionner ici quand ces deux
dossiers (plus lus par Argo CD) seront supprimés.
