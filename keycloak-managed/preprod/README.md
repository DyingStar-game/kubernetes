# Keycloak preprod (opérateur)

> ⚠ **Ce dossier n'est plus déployé.** Argo CD lit le chart commun
> [`../chart`](../chart) avec `values-preprod.yaml`. Les manifestes ci-dessous ne
> servent plus que de référence, jusqu'à leur suppression : toute modif se fait
> dans le chart. La documentation reste valable.

Ressources Keycloak de **preprod**, réconciliées par l'opérateur upstream
(`keycloak-k8s-resources` `26.8.2`) installé par
[`argocd/preprod/infra/keycloak-app.yaml`](../../argocd/preprod/infra/keycloak-app.yaml),
dans le namespace `keycloak-operator`.

L'opérateur tourne en **cluster-wide** (source upstream `kubernetes/cluster-wide`,
env `JOSDK_ALL_NAMESPACES`) : il observe les CR de **tous** les namespaces. Les
ressources de ce dossier vivent donc dans le namespace du jeu
**`dyingstar-preprod`** (namespace explicite dans chaque manifeste) — au même
endroit que les services applicatifs qui consomment ce Keycloak. Une seconde
instance (prod, namespace `dyingstar-prod`) pourra être ajoutée plus tard sans
nouvelle installation d'opérateur.

C'est l'équivalent preprod de [`keycloak-managed/dev/`](../dev)
(dev-local), en remplacement du chart Helm [`keycloak/`](../keycloak)
(image custom + `start --import-realm`), pour un modèle déclaratif piloté par
l'opérateur.

## Contenu

| Fichier | Rôle |
| --- | --- |
| `00-cnpg-cluster.yaml` | Cluster CloudNativePG `keycloak-db` |
| `03-keycloak.yaml` | CR `Keycloak` (image custom, issuer `https://auth-preprod.dyingstar-game.com`, DB CNPG) |
| `04-realm-import.yaml` | `KeycloakRealmImport` du realm `dyingstar` (37 rôles + `npc`, groupe `npcs`, launcher, clients `svc-*` et `npc-login`) |
| `05-httproute.yaml` | `HTTPRoute` `auth-preprod.dyingstar-game.com` (listener Traefik `keycloak`, HTTPS) |
| `06-service-clients.yaml` | `KeycloakOIDCClient` `svc-*` (`svc-game`, `svc-market`, `svc-inventory`, `svc-mission`, `svc-admin`, `svc-economie`, `svc-social`, `svc-chat`, `svc-universesimulator`, `svc-npc`) + `npc-login` (direct grant des PNJ) — secrets hors-bande |
| `07-discord-bootstrap-job.yaml` | Job PostSync : provider Discord via `bootstrap-discord-idp.sh` |
| `08-role-bootstrap-job.yaml` | Job PostSync idempotent : (re)crée les rôles de capacité du realm, **les mappers d'audience** des clients `svc-*` **et réassigne les rôles de `svc-chat`** à son service account ; socle des comptes PNJ : groupe `npcs`, user profile, client `npc-login`, permission FGAP v2 de `svc-npc` (voir § Wipe et `../dev/import/README.md` § NPC accounts) |

## Pré-requis : Secrets hors-bande

Ces Secrets sont créés **à la main** dans le namespace `dyingstar-preprod`
**avant** le premier sync — ils ne sont **jamais** commités (contrairement au
dev-local qui inline des valeurs DEV ONLY). Exécuter avec le contexte preprod :

```bash
CTX=dyingstar   # contexte kubectl du cluster preprod
NS=dyingstar-preprod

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

# 3. Discord (developer portal, redirect URI :
#    https://auth-preprod.dyingstar-game.com/realms/dyingstar/broker/discord/endpoint)
kubectl --context "$CTX" -n "$NS" create secret generic keycloak-discord \
  --from-literal=DISCORD_CLIENT_ID='<id>' \
  --from-literal=DISCORD_CLIENT_SECRET='<secret>'

# 4. Secrets des clients de service (clé `secret`), un par `svc-*`
# + `dyingstar-admin` : client de connexion du panneau d'admin (flow standard)
# + `npc-login` : connexion des PNJ (direct grant), lu aussi par service-npc
for c in svc-game svc-market svc-inventory svc-mission svc-admin svc-economie svc-social svc-chat svc-universesimulator svc-npc dyingstar-admin npc-login; do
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

Les mêmes secrets client (`svc-*-client-secret`) doivent aussi exister sous les
noms attendus par les charts applicatifs — même namespace (`dyingstar-preprod`)
depuis le déménagement de l'instance, mais noms différents :

| Client Keycloak | Secret applicatif (`dyingstar-preprod`) |
| --- | --- |
| `svc-mission` | `service-mission-mission-client` (clé `secret`) |
| `svc-market` | `service-market-market-client` (clé `secret`) |
| `svc-inventory` | `service-inventory-inventory-client` (clé `secret`) |
| `svc-economie` | `service-economie-economie-client` (clé `secret`) |
| `svc-social` | `service-social-mqtt-client` (clé `secret`) — client MQTT du publisher de notifications |
| `svc-chat` | `textchat-social-client` (clé `secret`) — client d'appel de l'API social par chatauth |
| `svc-universesimulator` | `service-universesimulator-universesimulator-client` (clé `secret`) |

Exceptions : le chart `dyingstar-admin` (panneau d'admin) lit directement
`dyingstar-admin-client-secret` et `svc-admin-client-secret`
(`dyingstar-admin/values-preprod.yaml`), et le chart `service-npc` lit
directement `svc-npc-client-secret` et `npc-login-client-secret`
(`service-npc/values-preprod.yaml`) : rien à dupliquer.

### Secrets propres à `service-npc`

Hors Keycloak, le service `npc` attend aussi (namespace `dyingstar-preprod`) :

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

### Secret `X-Internal-Key` par service applicatif

Chaque chart `service-*` référence, en `env`, le Secret littéral
`service-<nom>-internal-key` (clé `INTERNAL_API_KEY`) pour lire/envoyer le
header `X-Internal-Key`. En preprod `internalApiKey.create` reste à `false`
(donc le chart ne le crée **pas**) : il doit exister **hors-bande** dans le
namespace applicatif, sinon le pod reste en `CreateContainerConfigError`.

Une **même** valeur est utilisée par tous les services (le header est partagé) :

```bash
NS=dyingstar-preprod
KEY="$(openssl rand -hex 32)"
for s in service-economie service-social service-inventory service-market service-mission; do
  kubectl --context "$CTX" -n "$NS" create secret generic "${s}-internal-key" \
    --from-literal=INTERNAL_API_KEY="$KEY"
done
```

> Ces Secrets ne sont pas liés à Keycloak : ils portent un secret partagé entre
> services, pas une identité `client_credentials`.

## Supervision externe (Zabbix → Cachet)

Le serveur Zabbix (`monitoring.dyingstar-game.com`) vérifie ce Keycloak **depuis
l'extérieur du cluster**, puis met à jour le composant « Authentification »
de [status.dyingstar-game.com](https://status.dyingstar-game.com). Les
templates, le webhook Cachet et le reste de la configuration sont décrits dans
[`zabbix/README.md`](../../zabbix/README.md).

- `https://auth-preprod.dyingstar-game.com/health/ready` : santé de Keycloak, y compris celle de la base.
  C'est l'interface de management (port 9000), publiée par la règle `/health`
  de `05-httproute.yaml`. Le Middleware `keycloak-health-allowlist`
  (`09-admin-allowlist.yaml`) n'autorise que Zabbix (94.76.229.155) et la
  maison ; tout autre client reçoit 403. `/metrics` n'est pas publié.
- `https://auth-preprod.dyingstar-game.com/realms/dyingstar/.well-known/openid-configuration` : vérifie
  que le service répond publiquement (DNS, certificat, issuer).

Si l'IP du serveur Zabbix change, mettez à jour `keycloak-health-allowlist`.

## Ordre de réconciliation (sync-waves)

1. `-1` : Cluster CNPG `keycloak-db` (le Secret DB doit déjà exister).
2. `0` : CR `Keycloak`.
3. `1` : `KeycloakRealmImport`.
4. `2` : `KeycloakOIDCClient`.
5. `3` : `HTTPRoute`.
6. `4` (hook PostSync) : Job Discord.
7. `5` (hook PostSync) : Job des rôles de capacité (`08-role-bootstrap-job.yaml`).

## Wipe

Le realm import est **create-only** (`--override=false`) : pour réappliquer une
modification de `04-realm-import.yaml`, il faut repartir d'une base neuve
(supprimer le PVC de `keycloak-db` dans `dyingstar-preprod`). Un wipe complet est
toléré.

> ⚠ Conséquence : ajouter un client (`svc-economie`) ou une audience
> (`inventory-api` / `social-api` sur `svc-market`, `social-api` sur
> `svc-inventory`) **n'a aucun effet** sur un realm déjà importé — hors wipe,
> il faut créer ces objets à la main via `kcadm.sh`, ou repartir de zéro.
> Même comportement en dev-local.
>
> Les **rôles** et les **mappers d'audience** sont en revanche couverts par le
> job PostSync `08-role-bootstrap-job.yaml` : il les recrée (idempotent,
> n'écrase et ne supprime rien) à chaque sync, ce qui évite l'erreur
> `Cannot assign role ... does not exist` sur les CR `KeycloakOIDCClient` et
> les tokens sans audience. Toute nouvelle capacité doit donc être ajoutée à
> `04-realm-import.yaml` **et** à la liste inline du job (mirrors documentés en
> tête du job et dans `import/README.md`).
