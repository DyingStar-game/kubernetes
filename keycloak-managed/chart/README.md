# Keycloak preprod et prod (opérateur, chart commun)

Un seul chart pour les deux Keycloak gérés par l'opérateur upstream
(`keycloak-k8s-resources` `26.8.2`) :

| | Preprod | Prod |
| --- | --- | --- |
| Application Argo CD | [`argocd/preprod/infra/keycloak-app.yaml`](../../argocd/preprod/infra/keycloak-app.yaml) (branche `develop`) | [`argocd/prod/infra/keycloak-app.yaml`](../../argocd/prod/infra/keycloak-app.yaml) (branche `main`) |
| Cluster (kube-context) | `dyingstar` (maison) | `dyingstar-prod` (Ikoula, [`cluster-prod/`](../../cluster-prod)) |
| Values | [`values-preprod.yaml`](values-preprod.yaml) | [`values-prod.yaml`](values-prod.yaml) |
| Issuer | `https://auth-preprod.dyingstar-game.com` | `https://auth.dyingstar-game.com` (DNS : A 213.246.57.140 et A 109.238.11.20, les deux nœuds Traefik) |
| Namespace | `dyingstar-preprod` (existant) | `dyingstar-prod` (créé par le chart, jamais supprimé avec l'app) |
| Image | `keycloak:develop` | tag de release `keycloak:vX.Y.Z` (§ Montée de version) |

L'opérateur tourne en **cluster-wide** (source upstream `kubernetes/cluster-wide`,
env `JOSDK_ALL_NAMESPACES`, namespace `keycloak-operator`) : il observe les CR
de **tous** les namespaces. Les ressources du chart vivent donc dans le
namespace du jeu, au même endroit que les services qui consomment ce Keycloak
(namespace explicite dans chaque manifeste).

Ne sont pas concernés : le dev local ([`keycloak-managed/dev/`](../dev), même
modèle d'opérateur) et dev-shared (chart Helm [`keycloak/`](../../keycloak),
`auth.dev.dyingstar-game.space`).

## Contenu

| Template | Rôle |
| --- | --- |
| `00-namespace.yaml` | Namespace du jeu (`createNamespace`, prod seulement), `Prune=false,Delete=false` |
| `00-cnpg-cluster.yaml` | Cluster CloudNativePG `keycloak-db` |
| `03-keycloak.yaml` | CR `Keycloak` (image custom, issuer, base CNPG) |
| `04-realm-import.yaml` | `KeycloakRealmImport` du realm `dyingstar` (37 rôles + `npc`, groupe `npcs`, launcher, clients `svc-*` et `npc-login`) |
| `05-httproute.yaml` | `HTTPRoute` de l'issuer (listener Traefik `keycloak`, HTTPS) ; `/admin`, `/realms/master` et `/health` filtrés par IP |
| `06-service-clients.yaml` | `KeycloakOIDCClient` `svc-*` (`svc-game`, `svc-market`, `svc-inventory`, `svc-mission`, `svc-law`, `svc-admin`, `svc-economie`, `svc-social`, `svc-chat`, `svc-universesimulator`, `svc-npc`, `svc-npc-client`) + `dyingstar-admin` + `npc-login` (direct grant des PNJ), secrets hors bande |
| `07-discord-bootstrap-job.yaml` | Job PostSync : provider Discord via `bootstrap-discord-idp.sh` |
| `08-role-bootstrap-job.yaml` | Job PostSync idempotent : (re)crée les rôles de capacité du realm, **les mappers d'audience** des clients `svc-*` **et réassigne les rôles de `svc-chat`** à son service account ; socle des comptes PNJ : groupe `npcs`, user profile, client `npc-login`, permission FGAP v2 de `svc-npc` (§ Wipe et `../dev/import/README.md` § NPC accounts) |
| `10-network-policies.yaml` | NetworkPolicies du serveur et de la base (§ NetworkPolicies) |
| `_helpers.tpl` | Noms publics construits à partir de `envSuffix`, image |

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
| `traefikPeers` | Sources Traefik des NetworkPolicies (10) : `namespaceSelector` à la maison, `ipBlock` des nœuds en prod (Traefik en réseau hôte, invisible comme pod pour Calico) |
| `observabilityNamespace` | Namespace d'Alloy : `observability` à la maison, `k8s-monitoring` en prod |

Les filtres d'IP ne sont pas ici : `/admin` et `/realms/master` passent par
`admin-allowlist`, `/health*` par `monitoring-allowlist`, Middlewares partagés
du namespace, définis une fois par cluster dans
[`ip-allowlists/`](../../ip-allowlists/README.md).

Un nouvel écart voulu entre la preprod et la prod se fait par une valeur, jamais
par une copie de template. Il se déclare aussi dans
[`scripts/env-drift/rules.yaml`](../../scripts/env-drift/rules.yaml) (app
`keycloak`), sinon le rapport d'écarts le signale.

## Ordre de réconciliation (sync-waves)

1. `-2` : Namespace (prod).
2. `-1` : Cluster CNPG `keycloak-db` (le Secret de la base doit déjà exister).
3. `0` : CR `Keycloak`.
4. `1` : `KeycloakRealmImport`.
5. `2` : `KeycloakOIDCClient`.
6. `3` : `HTTPRoute`, NetworkPolicies.
7. `4` (hook PostSync) : job Discord.
8. `5` (hook PostSync) : job des rôles de capacité.

Les deux jobs PostSync repassent à chaque sync : c'est voulu (idempotents),
mais un écart permanent dans Argo CD les rejouerait en boucle. D'où les valeurs
par défaut de l'API écrites en toutes lettres dans `05-httproute.yaml`.

## Secrets hors bande

Créés **à la main** dans le namespace de l'environnement, **avant** le premier
sync, **jamais** commités (contrairement au dev local, qui inline des valeurs
DEV ONLY) :

```bash
CTX=dyingstar        NS=dyingstar-preprod   # preprod
# CTX=dyingstar-prod NS=dyingstar-prod      # prod (le namespace est créé par le chart :
#   le créer d'abord à la main si les Secrets passent avant le premier sync)

# 1. Admin master : compte humain + service account de l'opérateur
kubectl --context "$CTX" -n "$NS" create secret generic keycloak-bootstrap-user \
  --from-literal=username=admin \
  --from-literal=password="$(openssl rand -base64 24)"

# Le service account admin : l'opérateur lit `client-id` / `client-secret`.
# `client-id` DOIT être `operator-admin` (valeur par défaut de l'opérateur) ;
# `client-secret` : valeur hexadécimale indépendante. Pas de caractères
# spéciaux (`+`, `/`, `=`…) : l'opérateur ne les encode pas et Keycloak répond
# `invalid_client_credentials` (401 sur les `KeycloakOIDCClient`).
# Keycloak ne crée `operator-admin` (et l'admin console) que sur un realm
# `master` vide : sur une base migrée, créer le client à la main (confidentiel,
# service account, rôle `admin` de `master`, même secret), puis redémarrer
# l'opérateur pour qu'il relise ce Secret.
kubectl --context "$CTX" -n "$NS" create secret generic keycloak-admin \
  --from-literal=client-id=operator-admin \
  --from-literal=client-secret="$(openssl rand -hex 32)"

# 2. Base de données
kubectl --context "$CTX" -n "$NS" create secret generic keycloak-db-secret \
  --from-literal=username=keycloak \
  --from-literal=password="$(openssl rand -base64 32)"

# 3. Discord : une application par environnement (§ Discord)
kubectl --context "$CTX" -n "$NS" create secret generic keycloak-discord \
  --from-literal=DISCORD_CLIENT_ID='<id>' \
  --from-literal=DISCORD_CLIENT_SECRET='<secret>'

# 4. Secrets des clients de service (clé `secret`), un par `svc-*`
# + `dyingstar-admin` : client de connexion du panneau d'admin (flow standard)
# + `npc-login` : connexion des PNJ (direct grant), lu aussi par service-npc
for c in svc-game svc-market svc-inventory svc-mission svc-law svc-admin svc-economie svc-social svc-chat svc-universesimulator svc-npc svc-npc-client dyingstar-admin npc-login; do
  kubectl --context "$CTX" -n "$NS" create secret generic "${c}-client-secret" \
    --from-literal=secret="$(openssl rand -hex 32)"
  # Opérateur >= 26.8.0 : un Secret de `auth.secretRef` doit porter ce label.
  kubectl --context "$CTX" -n "$NS" label secret "${c}-client-secret" \
    operator.keycloak.org/kind=KeycloakOIDCClient
done
```

> Keycloak >= 26.8.2 : l'API d'admin exige le client scope intégré
> `kc-admin-api` sur le token. `operator-admin` (realm `master`) et `svc-npc`
> le reçoivent en default client scope par le job
> `08-role-bootstrap-job.yaml` (section 10) ; sans lui ils prennent un 401.

### Secrets des services du jeu (preprod)

Les services du jeu n'existent qu'en preprod pour l'instant ; en prod, ils
suivront le même modèle (étape 8). Les mêmes secrets client
(`svc-*-client-secret`) doivent aussi exister sous les noms attendus par les
charts applicatifs, dans le même namespace :

| Client Keycloak | Secret applicatif (`dyingstar-preprod`) |
| --- | --- |
| `svc-mission` | `service-mission-mission-client` (clé `secret`) |
| `svc-law` | `service-law-law-client` (clé `secret`) |
| `svc-market` | `service-market-market-client` (clé `secret`) |
| `svc-inventory` | `service-inventory-inventory-client` (clé `secret`) |
| `svc-economie` | `service-economie-economie-client` (clé `secret`) |
| `svc-social` | `service-social-mqtt-client` (clé `secret`) : client MQTT du publisher de notifications |
| `svc-chat` | `textchat-social-client` (clé `secret`) : client d'appel de l'API social par chatauth |
| `svc-universesimulator` | `service-universesimulator-universesimulator-client` (clé `secret`) |

Exceptions : le chart `dyingstar-admin` (panneau d'admin) lit directement
`dyingstar-admin-client-secret` et `svc-admin-client-secret`
(`dyingstar-admin/values-preprod.yaml`), et le chart `service-npc` lit
directement `svc-npc-client-secret`, `svc-npc-client-client-secret` et
`npc-login-client-secret`
(`service-npc/values-preprod.yaml`) : rien à dupliquer.

Hors Keycloak, `service-npc` attend aussi :

```bash
# Base CNPG `npc-db` (service-npc/database-preprod/) : clé `password`
kubectl --context "$CTX" -n "$NS" create secret generic npc-db-auth \
  --from-literal=username=npc \
  --from-literal=password="$(openssl rand -hex 32)"

# Clé AES-256-GCM qui scelle en base les mots de passe des comptes PNJ
# (services/npc/src/crypto.rs) : base64 de 32 octets aléatoires. ⚠ La perdre
# ou la changer rend les mots de passe stockés illisibles : svc-npc devra les
# réinitialiser.
kubectl --context "$CTX" -n "$NS" create secret generic service-npc-password-key \
  --from-literal=key="$(openssl rand -base64 32)"
```

Chaque chart `service-*` référence aussi le Secret `service-<nom>-internal-key`
(clé `INTERNAL_API_KEY`, header `X-Internal-Key`). En preprod,
`internalApiKey.create` reste à `false` : il doit exister hors bande, sinon le
pod reste en `CreateContainerConfigError`. Une **même** valeur pour tous les
services (le header est partagé) ; ce n'est pas une identité Keycloak :

```bash
KEY="$(openssl rand -hex 32)"
for s in service-economie service-social service-inventory service-market service-mission; do
  kubectl --context "$CTX" -n "$NS" create secret generic "${s}-internal-key" \
    --from-literal=INTERNAL_API_KEY="$KEY"
done
```

## Discord

Une application Discord (developer portal) **par environnement**. OAuth2 →
Redirects :

- preprod : `https://auth-preprod.dyingstar-game.com/realms/dyingstar/broker/discord/endpoint`
- prod : `https://auth.dyingstar-game.com/realms/dyingstar/broker/discord/endpoint`

Le job PostSync `07-discord-bootstrap-job.yaml` configure le provider à partir
du Secret `keycloak-discord`. La connexion se fait par Discord seul (job 08,
section 11).

## Supervision externe (Zabbix → Cachet)

Le serveur Zabbix (`monitoring.dyingstar-game.com`) vérifie chaque Keycloak
**depuis l'extérieur du cluster**, puis met à jour le composant
« Authentification » de [status.dyingstar-game.com](https://status.dyingstar-game.com).
Les templates, le webhook Cachet et le reste de la configuration sont décrits
dans [`zabbix/README.md`](../../zabbix/README.md).

- `https://auth<suffix>.dyingstar-game.com/health/ready` : santé de Keycloak, y
  compris celle de la base. C'est l'interface de management (port 9000),
  publiée par la règle `/health` de `05-httproute.yaml` et filtrée par
  `monitoring-allowlist` (Zabbix et la maison ; tout autre client reçoit 403).
  `/metrics` n'est pas publié.
- `https://auth<suffix>.dyingstar-game.com/realms/dyingstar/.well-known/openid-configuration` :
  vérifie que le service répond publiquement (DNS, certificat, issuer).
- Prod seulement : la même découverte demandée à chacun des deux nœuds
  Traefik.

Si l'IP du serveur Zabbix change, mettre à jour la liste `monitoring` de
`ip-allowlists/values-<env>.yaml`.

## NetworkPolicies

`10-network-policies.yaml` : le serveur n'accepte le HTTP que de Traefik
(`traefikPeers`), de l'opérateur Keycloak, des jobs de bootstrap (07, 08) et de
service-npc ; son port de management que de l'opérateur, de Traefik et
d'Alloy (`observabilityNamespace`). La base CNPG n'accepte que Keycloak (serveur
et import du realm), db-backup, ses propres instances et l'opérateur CNPG.

**Un nouveau composant qui appelle `keycloak:8080` en interne doit y être
ajouté**, sinon ses appels expirent. Passer par l'URL publique (Traefik) n'en
demande pas.

## Wipe

Le realm import est **create-only** (`--override=false`) : pour réappliquer une
modification de `04-realm-import.yaml`, il faut repartir d'une base neuve
(supprimer le PVC de `keycloak-db`). Toléré en preprod ; **à éviter en prod**
(comptes joueurs).

> ⚠ Conséquence : ajouter un client ou une audience **n'a aucun effet** sur un
> realm déjà importé. Hors wipe, il faut créer ces objets à la main via
> `kcadm.sh`. Même comportement en dev local.
>
> Les **rôles** et les **mappers d'audience** sont en revanche couverts par le
> job PostSync `08-role-bootstrap-job.yaml` : il les recrée (idempotent,
> n'écrase et ne supprime rien) à chaque sync, ce qui évite l'erreur
> `Cannot assign role ... does not exist` sur les CR `KeycloakOIDCClient` et
> les tokens sans audience. Toute nouvelle capacité doit donc être ajoutée à
> `04-realm-import.yaml` **et** à la liste inline du job (miroirs documentés en
> tête du job et dans `../dev/import/README.md`). Supprimer ou renommer un rôle
> ne le retire pas de Keycloak : à faire à la main dans chaque environnement.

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

## Vérifier un rendu

```bash
helm template keycloak keycloak-managed/chart -f keycloak-managed/chart/values-preprod.yaml
helm template keycloak keycloak-managed/chart -f keycloak-managed/chart/values-prod.yaml
```

Sans fichier `values-<env>.yaml`, le rendu échoue (`namespace`, `image.tag`
obligatoires) : la prod ne peut pas hériter par erreur d'une valeur de preprod.
