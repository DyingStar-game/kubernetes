# Keycloak prod (opérateur)

> ⚠ **Ce dossier n'est plus déployé.** Argo CD lit le chart commun
> [`../chart`](../chart) avec `values-prod.yaml`. Les manifestes ci-dessous ne
> servent plus que de référence, jusqu'à leur suppression : toute modif se fait
> dans le chart. La documentation reste valable.

Keycloak de **prod** (`https://auth.dyingstar-game.com`) sur le cluster prod
dédié (contexte `dyingstar-prod`, voir [`cluster-prod/`](../../cluster-prod)),
réconcilié par l'opérateur upstream (`keycloak-k8s-resources` `26.8.2`) installé
par [`argocd/prod/infra/keycloak-app.yaml`](../../argocd/prod/infra/keycloak-app.yaml),
dans le namespace `keycloak-operator`. Les ressources vivent dans le namespace
du jeu **`dyingstar-prod`** (créé par `00-namespace.yaml`, jamais supprimé avec
l'app).

Miroir de [`../preprod`](../preprod), dont la documentation détaillée (rôle de
chaque fichier, ordre des sync-waves, wipe, mappers, `kc-admin-api`) vaut aussi
ici. Différences avec la preprod :

| Sujet | Prod |
| --- | --- |
| Hostname / issuer | `auth.dyingstar-game.com` (DNS : A 213.246.57.140 et A 109.238.11.20, les deux nœuds Traefik) |
| Image | tag de **release** `keycloak:vX.Y.Z`, jamais `develop` (§ Montée de version) |
| App Discord | application Discord **dédiée à la prod** (§ Discord) |
| Panneau d'admin | client `dyingstar-admin` prévu sur `https://admin.dyingstar-game.space` |
| Launcher | `rootUrl` `https://dyingstar-game.com` |
| Filtre `/admin` | IP publique de la maison seulement : Traefik prod est en réseau hôte et voit la vraie IP, pas de réflexion NAT |
| NetworkPolicies | Traefik autorisé par `ipBlock` (IP publiques et tunl0 des nœuds), pas par namespace : il n'est pas un pod pour Calico |
| Supervision | Alloy (namespace `k8s-monitoring`), vers le Grafana maison |
| Sauvegarde | `db-backup` prod (SFTP vers TrueNAS), pas de NFS à travers le tunnel |

## Montée de version de l'image

La preprod suit `develop` ; la prod ne bouge que sur décision :

1. modifier l'image (`services/keycloak`) sur `develop`, la valider en preprod ;
2. pousser un tag git `keycloak-vX.Y.Z` dans `services` : le workflow
   `build-prod-keycloak.yaml` construit `harbor.dyingstar-game.space/dyingstar/keycloak:vX.Y.Z`
   (et `latest`, inutilisé ici). Si l'image custom change sans nouvelle
   version upstream : suffixe, `keycloak-v26.8.2-2` ;
3. PR qui change le tag dans `03-keycloak.yaml`, `07-discord-bootstrap-job.yaml`
   et `08-role-bootstrap-job.yaml`. Si la version upstream change, monter
   l'opérateur (`targetRevision` de l'app) **dans la même PR** : image et
   opérateur doivent rester alignés.

## Discord

Application **dédiée à la prod** (developer portal Discord), séparée de celle de
la preprod. OAuth2 → Redirects :
`https://auth.dyingstar-game.com/realms/dyingstar/broker/discord/endpoint`.
Le job PostSync `07-discord-bootstrap-job.yaml` configure le provider à partir
du Secret `keycloak-discord`.

## Supervision externe (Zabbix → Cachet)

Le serveur Zabbix (`monitoring.dyingstar-game.com`) vérifie ce Keycloak **depuis
l'extérieur du cluster**, puis met à jour le composant « Authentification »
de [status.dyingstar-game.com](https://status.dyingstar-game.com). Les
templates, le webhook Cachet et le reste de la configuration sont décrits dans
[`zabbix/README.md`](../../zabbix/README.md).

- `https://auth.dyingstar-game.com/health/ready` : santé de Keycloak, y compris celle de la base.
  C'est l'interface de management (port 9000), publiée par la règle `/health`
  de `05-httproute.yaml`. Le Middleware `keycloak-health-allowlist`
  (`09-admin-allowlist.yaml`) n'autorise que Zabbix (94.76.229.155) et la
  maison ; tout autre client reçoit 403. `/metrics` n'est pas publié.
- `https://auth.dyingstar-game.com/realms/dyingstar/.well-known/openid-configuration` : vérifie
  que le service répond publiquement (DNS, certificat, issuer).

Si l'IP du serveur Zabbix change, mettez à jour `keycloak-health-allowlist`.

## Secrets hors bande

Créés **à la main** dans `dyingstar-prod` avant le premier sync, **jamais**
commités. Mêmes règles que la preprod (valeurs hexadécimales pour
`client-secret`, label `operator.keycloak.org/kind=KeycloakOIDCClient`) :

```bash
CTX=dyingstar-prod
NS=dyingstar-prod
kubectl --context "$CTX" create namespace "$NS" --dry-run=client -o yaml | kubectl --context "$CTX" apply -f -

kubectl --context "$CTX" -n "$NS" create secret generic keycloak-bootstrap-user \
  --from-literal=username=admin \
  --from-literal=password="$(openssl rand -base64 24)"
kubectl --context "$CTX" -n "$NS" create secret generic keycloak-admin \
  --from-literal=client-id=operator-admin \
  --from-literal=client-secret="$(openssl rand -hex 32)"
kubectl --context "$CTX" -n "$NS" create secret generic keycloak-db-secret \
  --from-literal=username=keycloak \
  --from-literal=password="$(openssl rand -base64 32)"
# Application Discord de prod (§ Discord)
kubectl --context "$CTX" -n "$NS" create secret generic keycloak-discord \
  --from-literal=DISCORD_CLIENT_ID='<id>' \
  --from-literal=DISCORD_CLIENT_SECRET='<secret>'

for c in svc-game svc-market svc-inventory svc-mission svc-admin svc-economie svc-social svc-chat svc-universesimulator svc-npc dyingstar-admin npc-login; do
  kubectl --context "$CTX" -n "$NS" create secret generic "${c}-client-secret" \
    --from-literal=secret="$(openssl rand -hex 32)"
  kubectl --context "$CTX" -n "$NS" label secret "${c}-client-secret" \
    operator.keycloak.org/kind=KeycloakOIDCClient
done
```

Les secrets applicatifs dérivés (`service-*-client`, `*-internal-key`…) seront
créés avec les services de prod, sur le modèle du README preprod.
