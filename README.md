# StarDeception Kubernetes

Helm charts for the **DyingStar** gaming platform microservices.

## Environments

| Environment | Cluster (kube-context) | Namespace | Git branch followed by Argo CD | Images |
|-------------|------------------------|-----------|--------------------------------|--------|
| **Production** | `dyingstar-prod` (Ikoula) | `dyingstar-prod` | `main` | release tags `vX.Y.Z` |
| **Preprod** | `dyingstar` (home) | `dyingstar-preprod` | `develop` | `develop` |
| **Dev Shared** | `dyingstar` (home) | `dyingstar-dev-shared` | `develop` | — |
| **Dev Local** | k3d on the developer's machine | `dyingstar` | the developer's local checkout (`file:///mnt/local-repo.git`) | `develop` / local builds |

**Branches: `develop` = preprod, `main` = prod.** Pull requests target `develop`; prod is updated by
merging the « Promotion vers la prod » PR (`develop` → `main`). The rules (where to put a change,
naming, long-running work behind flags, urgent prod fixes, the drift report) are in
[`docs/ENVIRONMENTS.md`](docs/ENVIRONMENTS.md) — summarised for Claude Code in [`CLAUDE.md`](CLAUDE.md).

## Charts

| Chart | Purpose | Source Repo |
|-------|---------|-------------|
| `godotserver` | Godot multiplayer game server (headless service) | `../DyingStar` |
| `horizon` | Horizon game server (NodePort, high CPU) | `../horizonserver` |
| `service-resourcesdynamic` | Dynamic resource manager API + WebSocket, with PostgreSQL | `../services/resourcesDynamic` |
| `service-economie` | Economie service API + WebSocket (currencies, wallets, transactions), with PostgreSQL | `../services/economie` |
| `service-social` | Social service API + WebSocket (friends, chat, presence), with PostgreSQL | `../services/social` |
| `service-mission` | Mission service API + WebSocket (missions, objectives), with PostgreSQL | `../services/mission` |
| `service-law` | Law service API (laws of each jurisdiction, offences, fines, permits), with PostgreSQL | `../services/law` |
| `service-market` | Market service API + WebSocket (listings, orders, trades), with PostgreSQL | `../services/market` |
| `service-inventory` | Inventory service API + WebSocket (items, stacks, stock), with PostgreSQL | `../services/inventory` |
| `service-universesimulator` | Universe simulator API (Rust): warehouse stocks, production/consumption, supply missions, prices, federation treasury, with PostgreSQL | `../services/universesimulator` |
| `service-npc` | NPC service (Rust): drives the game's NPCs — real Keycloak users of group `npcs` logged into Horizon — with an internal admin API (port 9400) and PostgreSQL; pinned on `dyingstarnode2` in preprod | `../services/npc` |
| `keycloak` | Keycloak identity provider, Helm chart of the dev-shared instance (preprod and prod use the Keycloak Operator with `keycloak-managed/chart/`, dev-local with `keycloak-managed/dev/`) | `../services/keycloak` |
| `livekit` | LiveKit Server (WebRTC SFU + TURN) for voice/video rooms | `../services/livekit` |
| `service-persistence` | Persistence service — ScyllaDB-backed data layer (Rust) | `../services/persistence` |
| `dyingstar-admin` | Admin panel — Hono BFF serving the React SPA (`admin-preprod.dyingstar-game.space`, `admin.dyingstar.local`); Keycloak client `dyingstar-admin` in `keycloak-managed/` | `../adminpanel` |
| `dev-services` | Shared developer infrastructure (PostGIS) | — |
| `ip-allowlists` | Shared Traefik IP allowlists (`admin-allowlist`, `monitoring-allowlist`), one definition per cluster, generated in each namespace that uses them | — |
| `nextcloud` | Nextcloud 3D asset library (TrueNAS/NFS storage, GitHub login via Keycloak) — dev-shared only | — |

## Repository Structure

```
├── .github/
│   ├── copilot-instructions.md
│   └── workflows/
│       ├── deploy-prod.yaml       # CD: repository_dispatch → dyingstar-prod
│       └── deploy-preprod.yaml    # CD: repository_dispatch → dyingstar-preprod
├── godotserver/                   # Helm chart
├── horizon/                       # Helm chart
├── service-resourcesdynamic/      # Helm chart
│   └── database/                  #   raw manifests: CNPG Cluster (dev-local, ArgoCD 2nd source)
├── service-economie/              # Helm chart (+ database/ dev; CNPG Cluster in templates/ for preprod/prod)
├── service-social/                # Helm chart (+ database/ dev; CNPG Cluster in templates/ for preprod/prod)
├── service-mission/               # Helm chart (+ database/ dev; CNPG Cluster in templates/ for preprod/prod)
├── service-law/                   # Helm chart (+ database/ dev; CNPG Cluster in templates/ for preprod)
├── service-market/                # Helm chart (+ database/ dev; CNPG Cluster in templates/ for preprod/prod)
├── service-inventory/             # Helm chart (+ database/ dev; CNPG Cluster in templates/ for preprod/prod)
├── service-universesimulator/     # Helm chart (+ database/ dev; CNPG Cluster in templates/ for preprod/prod)
├── service-npc/                   # Helm chart (+ database/ dev, database-preprod/), internal only
├── keycloak/                      # Helm chart (prod only)
├── livekit/                       # Helm chart
├── service-persistence/           # Helm chart
├── dyingstar-admin/               # Helm chart (admin panel, no database)
├── dev-services/                  # Helm chart (shared dev infra)
├── nextcloud/                     # Helm chart (shared dev infra, 3D asset library)
├── keycloak-managed/              # Keycloak opérateur (Raw manifests)
│   ├── dev/                       #   dev-local (operator CR + CNPG + realm)
│   └── preprod/                   #   preprod (operator CR + CNPG + realm + Discord job)
├── argocd/                        # ArgoCD Applications (dev + preprod)
├── dev-projects.yaml              # Local build targets (read by build-and-deploy)
├── scripts_linux/                 # Linux/macOS scripts (bash)
└── scripts_windows/               # Windows scripts (PowerShell)
```

Each chart contains:
- `values.yaml` — base (env-neutral) defaults
- `values-prod.yaml` — production overrides
- `values-preprod.yaml` — preprod overrides
- `values-dev.yaml` — local dev overrides (minikube, deployed by ArgoCD)

---

## Production / Preprod Deployment

Everything is deployed by **Argo CD** (app-of-apps `argocd/root-preprod.yaml` on `dyingstar`,
`argocd/root-prod.yaml` on `dyingstar-prod`): merging to `develop` deploys preprod, merging the
promotion PR to `main` deploys prod. See [`docs/ENVIRONMENTS.md`](docs/ENVIRONMENTS.md).

Service repos build and push their images to Harbor (`develop` for preprod, `vX.Y.Z` release tags
for prod), then can restart the preprod Deployment through `repository_dispatch`
(`.github/workflows/deploy-preprod.yaml`, also runnable by hand via `workflow_dispatch`).
It runs on `dyingstar-runners`, in the cluster: the API is not reachable from GitHub's runners:

```bash
curl -X POST \
  -H "Accept: application/vnd.github+json" \
  -H "Authorization: Bearer $GITHUB_TOKEN" \
  https://api.github.com/repos/OWNER/kubernetes/dispatches \
  -d '{"event_type":"deploy-preprod","client_payload":{"chart":"horizon"}}'
```

A new prod image version is promoted by a PR that changes the tag in `values-prod.yaml` (never
`develop` / `latest` in prod).

## Local Development (minikube + ArgoCD)

### Introduction

We use tools, working all on Linux and Windows.

It permit to have something very close to the preprod and prod and working on same way on different Operating Systems.

The local stack runs on minikube: ArgoCD reconciles the Applications declared in
`argocd/dev/` into the namespace `dyingstar`, each chart being rendered with its
`values-dev.yaml`. By default every service uses the `develop` image from Harbor —
you only build locally the service you are working on.

The Applications are grouped in **sets**, so a machine only runs what its job needs
(see [Service sets](#service-sets)).

See [Refacto.md](Refacto.md) for the detailed / manual installation guide.

### Prerequisites

- [minikube](https://minikube.sigs.k8s.io/docs/start/)
- [kubectl](https://kubernetes.io/docs/tasks/tools/)
- [Helm](https://helm.sh/docs/intro/install/)
- Docker (under Windows, docker on WSL)
- [Telepresence](https://telepresence.io/docs/install/client)
- Sibling service repos cloned (only those you build locally):
  - `../DyingStar` — godotserver
  - `../horizonserver` — horizon
  - `../services/resourcesDynamic` — service-resourcesdynamic
  - `../services/keycloak` — keycloak
  - `../services/livekit` — livekit
  - `../services/persistence` — service-persistence
- [freelens](https://freelensapp.github.io/), used to manage pods and deployments in an UI

### Service sets

`argocd/dev/` keeps the preprod layout (`infra/`, `game/`, `observability/`), with the sets as
sub-folders (`infra/core`, `game/core`, `game/server`, `game/server-idle`, `game/gameplay`, `game/voice`, `game/admin`). Each set is
synced by its own root Application (`argocd/dev/root/sets/<set>.yaml`). `root-dev` only deploys the AppProjects; the sets are
applied on demand.

| Set | Contents | Needed for |
|---|---|---|
| `core` | `infra/core` (argocd, cert-manager, cnpg-op, traefik, keycloak, telepresence traffic-manager) + `game/core` (horizon, service-resourcesdynamic, service-persistence) | the minimum to run Godot + Horizon: login, game server, and the two services horizon needs to load a playable world (planets, items) |
| `server` | godotserver (the game server image) | the game server in the cluster. Default |
| `server-idle` | godotserver as an idle placeholder pod | a server run from your sources behind a Telepresence intercept: keeps the workload to intercept, without the Godot image (~1 Gi less). Exclusive with `server` |
| `gameplay` | inventory, economie, market, mission, social, npc, universesimulator, textchat | game-side services |
| `voice` | livekit (+ its redis) | proximity voice: also set `livekit.enabled: true` in `horizon/values-dev.yaml` |
| `admin` | dyingstar-admin, service-monitoring | back-office |
| `observability` | grafana, prometheus, loki, tempo, k8s-monitoring | metrics, logs, traces. Not deployed by default (~1.5 Gi): add it on demand |

```bash
./scripts_linux/start-dev.sh --sets core            # level designers / artists
./scripts_linux/start-dev.sh --sets core,gameplay   # default is every set except observability
./scripts_linux/sets-dev.sh list                    # what is deployed
./scripts_linux/sets-dev.sh add observability       # add a set to a running cluster
./scripts_linux/sets-dev.sh remove gameplay         # remove one (its apps are pruned)
```

Start order. `start-dev` applies `core` first and waits for it to be healthy before the other
sets. Inside `core`, `argocd.argoproj.io/sync-wave` on the Applications orders them: 0 cert-manager,
cnpg-op, traefik, argocd; 1 keycloak; 2 service-persistence, service-resourcesdynamic; 3 godotserver,
horizon. This only orders a *sync* (first install, new commit): when minikube itself restarts, kubelet
restarts every pod at once and some crash-loop for a few minutes until their database is up.

`core` is always deployed, plus exactly one of `server` / `server-idle` (horizon waits for the game
server, so `start-dev` applies it together with `core`; `sets-dev.sh add server-idle` switches a running
cluster). In idle mode do not run `build-and-deploy.sh godotserver`: it would patch the Godot image
over the placeholder. The dev panel picks the sets from the profile
(`"sets": [...]` in `devpanel-ui/profiles/<id>.json`).

Migrating a cluster created before the sets: the next `start-dev.sh` run applies the
new roots, which adopt the existing Applications (the old `root-game`, `root-infra`
and `root-observability` are pruned without deleting their children).

### Quick Start

Every script relocates itself to the repository root, so it can be run from anywhere.

```bash
# 1. Check the dependencies
./scripts_linux/check-dev.sh

# 2. Start minikube + the whole stack (ArgoCD, Traefik, game services)
./scripts_linux/start-dev.sh

# 3. Stop / clean up the environment
./scripts_linux/clean-dev.sh
```

```powershell
# Windows equivalents
.\scripts_windows\check-dev.ps1
.\scripts_windows\start-dev.ps1
.\scripts_windows\clean-dev.ps1
```

**BE CAREFUL: the creation of the services can take 10 to 25 minutes**, depending on your
computer. Follow them in freelens, in the namespace `dyingstar`: all pods must be
`Running`.

### Dev panel

The steps above can also be driven from one window: [`devpanel-ui/`](devpanel-ui/README.md) is a
desktop panel (Windows and Linux) that starts the stack in the right order, shows the state of
every pod, and keeps all their logs searchable in one place. It runs the scripts of this
repository; it does not replace them, so everything it does can still be done by hand.

Installers are on the Releases page (`devpanel-v*`), or run it from the sources:

```bash
cd devpanel-ui
npm ci
npm start
```

New to the project? Its setup assistant and
[devpanel-ui/docs/getting-started.md](devpanel-ui/docs/getting-started.md) go from an empty
machine to the game world.

`start-dev` takes one option, `--no-tunnel` (`-NoTunnel` on Windows): it stops once the cluster
and ArgoCD are in place, without starting `minikube tunnel` or editing the hosts file. Nothing
then needs sudo or an administrator console. Use it when you reach the cluster another way, or
only want it installed.

### Client URL

In the dyingstar repository (godot files), edit `client.ini`:

```ini
[network]
websocket_url="ws://horizon.dyingstar.local:80"
```

This route goes through Traefik and needs `minikube tunnel` running plus the
`/etc/hosts` entries written by `start-dev.sh`. As an alternative (and the only way to
reach the cluster from another machine of the LAN), use the port-forward relay:

```bash
./scripts_linux/expose-horizon.sh          # binds 0.0.0.0:7040 → horizon
```

```powershell
.\scripts_windows\expose-horizon.ps1
```

then set `websocket_url="ws://127.0.0.1:7040"` (or `ws://<host-LAN-ip>:7040`).

### Keycloak (dev-local, via Operator)

The dev-local identity provider is **not** the Helm chart anymore: it is a
`Keycloak` custom resource reconciled by the **upstream Keycloak Operator**.
Both the operator and our CRs are declared by a single infra Application,
[`argocd/dev/infra/core/keycloak-app.yaml`](argocd/dev/infra/core/keycloak-app.yaml)
(name `keycloak`, project `infra`), with two sources:

- `github.com/keycloak/keycloak-k8s-resources` @ `26.8.2`, path `kubernetes` —
  the operator and its CRDs
- this repo, path [`keycloak-managed/dev/`](keycloak-managed/dev) — our own resources:

| File | Role |
| --- | --- |
| `00-cnpg-cluster.yaml` | PostgreSQL via CloudNativePG (opérateur déjà installé par `argocd/dev/infra/core/cnpg-op-app.yaml`), PVC 1Gi |
| `01-db-secret.yaml` | Credentials de la base, partagées entre le bootstrap CNPG et la CR Keycloak |
| `02-admin-secret.yaml` | Credentials admin fixes (`admin` / `devpass`) via `spec.bootstrapAdmin` |
| `03-keycloak.yaml` | La CR Keycloak (base, hostname, proxy, ressources) + feature `client-admin-api:v2` requise par les CRs clients |
| `04-realm-import.yaml` | Realm `dyingstar`, rôles de capacité, clients OIDC (dont `svc-*` + mappers d'audience), importé par le job `kcadm` de l'opérateur |
| `05-httproute.yaml` | Exposition via la Gateway Traefik |
| `06-service-clients.yaml` | Clients de service `KeycloakOIDCClient` (`svc-game`, `svc-market`, `svc-inventory`, `svc-mission`, `svc-admin`, `svc-economie`, `svc-universesimulator`, `svc-npc`) + `npc-login` (direct grant des PNJ) : `secretRef` + rôles du service account, et leurs Secrets dev (`*-client-secret`) |
| `07-role-bootstrap-job.yaml` | Job PostSync idempotent : (re)crée les rôles de capacité du realm, **les mappers d'audience** des clients `svc-*` **et réassigne les rôles de `svc-chat`** à son service account, plus le socle des comptes PNJ (groupe `npcs`, user profile, client `npc-login`, permission FGAP v2 de `svc-npc`) — indispensable car l'import est create-only (`--override=false`), un objet ajouté après le 1er import n'existerait jamais |

Key points:

- **The CR lives in the `keycloak` namespace, not `dyingstar`.** The operator
  Deployment ships with
  `QUARKUS_OPERATOR_SDK_CONTROLLERS_KEYCLOAKCONTROLLER_NAMESPACES=JOSDK_WATCH_CURRENT`,
  i.e. it only reconciles CRs living in its own namespace. Upstream also ships a
  `kubernetes/cluster-wide` kustomization (watches every namespace) — switching
  the infra Application to it would let this CR move to `dyingstar`, at the cost
  of a cluster-scoped operator.
- **One single issuer, with a readable name:**

  ```text
  http://auth.dyingstar.local/realms/dyingstar
  ```

  Same `auth.*` convention as prod (`auth.dyingstar-game.com`) and preprod
  (`auth-preprod.dyingstar-game.com`), in the dev `dyingstar.local` domain. It
  still is a *single* issuer for both callers, thanks to two settings:

  - `spec.hostname.hostname` is a **full URL and static**, so Keycloak only
    resolves scheme/port/context-path dynamically (from `X-Forwarded-*`). A token
    minted by the browser (port 80, through Traefik) and a token validated from a
    pod (port 8080, direct) carry the same `iss`.
  - `spec.hostname.backchannelDynamic: true` resolves the backchannel URLs
    (JWKS, token, userinfo) from the request headers, so an in-cluster caller
    gets internal URLs and never has to resolve `auth.dyingstar.local` (it only
    exists in `/etc/hosts`, via `hosts_config.txt` + `minikube tunnel`). This is
    why the hostname is a full URL — Keycloak requires the scheme.

  `spec.hostname.strict` is left `false`; it is ignored anyway once `hostname` is
  set, and it keeps the operator probes (which reach the server by IP) safe.
- **HTTP, listener `web` (port 80).** The dev Gateway certificate is self-signed
  (`traefik-default-cert`), so terminating TLS here would only add a browser
  warning on every login screen.
- Admin console: <http://auth.dyingstar.local/admin> (`admin` / `devpass`).
  `spec.bootstrapAdmin` only applies to the initial creation of the `master`
  realm: if you change the admin password in the console, this Secret no longer
  has any effect.
- **Three places must stay in sync** when changing the hostname:
  `spec.hostname.hostname` (03), `hostnames` (05) and `hosts_config.txt`.
- Test accounts of the realm `dyingstar` (password = user name): `devplayer`
  (realm import) and, recreated on every sync by section 10 of
  `07-role-bootstrap-job.yaml`, the admin panel's `dev-reader`, `dev-editor`,
  `dev-moderator`, `dev-admin` and the `player-*` of its `social` seed
  (mirror of `adminpanel/docker/keycloak/k8s-partial-import.json`, without
  `ynotna`).
  Admin panel <http://admin.dyingstar.local>: sign in as `dev-admin` / `dev-admin`.
- DEV ONLY credentials everywhere (`admin` / `devpass`, `keycloak` / `keycloak`,
  `devplayer` / `devplayer`, the test accounts above, `dyingstar-service`). Same
  rule as `keycloak/values-dev.yaml`: never reuse them anywhere else.

Health check:

```bash
kubectl get cluster -n keycloak                        # keycloak-db  1/1 Ready
kubectl get keycloak,keycloakrealmimport -n keycloak   # Ready=True
kubectl get httproute keycloak -n keycloak              # Accepted=True
curl -sI http://auth.dyingstar.local/realms/dyingstar/.well-known/openid-configuration
```

> **One-off cleanup.** Before this setup, the dev and the infra roots both
> declared an Application named `keycloak-operator-official`, which cannot
> coexist. There is now a single `keycloak` Application. If the old name lingers
> (or after a `git revert`), delete it once by hand:
> `kubectl delete application keycloak-operator-official -n argocd`.

### Keycloak — service identities (machine-to-machine, `client_credentials`)

The game server does not present a shared secret anymore: it asks Keycloak for a
token at
`POST /realms/dyingstar/protocol/openid-connect/token` with
`grant_type=client_credentials`, `client_id`, `client_secret`, and sends
`Authorization: Bearer <access_token>`. The APIs `economie` / `social` validate
that JWT against the realm JWKS and accept it only if `azp` is an allow-listed
client and `aud` targets their own API. **The realm-side contract below is coded
in the APIs; never rename any of it.**

| clientId | `aud` in the access token | realm roles on the service account |
| --- | --- | --- |
| `svc-game` | `economie-api`, `social-api`, `mission-api`, `market-api`, `inventory-api`, `universesimulator-api` | the 35 capacity roles of social / economie / inventory / mission / market (everything but `mission:escrow:politics` and `social:notify:write`), plus `usim:read`, `usim:deliver` — 37 in total |
| `svc-market` | `economie-api`, `inventory-api`, `social-api` | `economie:wallet:read`, `economie:wallet:credit`, `economie:wallet:debit`, `inventory:read`, `inventory:hold`, `inventory:transfer`, `social:corporation:read`, `social:group:read`, `social:profile:read` |
| `svc-inventory` | `economie-api`, `social-api`, `mission-api` | `economie:wallet:read`, `economie:wallet:credit`, `economie:wallet:debit`, `social:corporation:read`, `social:group:read`, `social:profile:read`, `mission:read` |
| `svc-mission` | `economie-api`, `social-api`, `inventory-api` | `economie:wallet:read`, `economie:wallet:credit`, `economie:wallet:debit`, `economie:politics:manage`, `social:corporation:read`, `social:group:read`, `social:profile:read`, `social:politics:read`, `social:standing:write`, `social:notify:write`, `inventory:read`, `inventory:transfer` |
| `svc-law` | `economie-api`, `social-api` | `economie:wallet:read`, `economie:wallet:debit`, `economie:wallet:credit`, `economie:politics:manage`, `social:standing:write`, `social:notify:write`, `social:profile:read`, `social:corporation:read`, `social:politics:read` |
| `svc-economie` | `social-api` | `social:corporation:read`, `social:group:read`, `social:profile:read`, `social:notify:write` |
| `svc-universesimulator` | `mission-api`, `inventory-api`, `social-api`, `economie-api` | `mission:read`, `mission:write`, `mission:escrow:politics`, `inventory:read`, `inventory:hold`, `inventory:transfer`, `inventory:credit`, `inventory:poi:manage`, `social:politics:read`, `social:politics:write`, `social:notify:write`, `economie:wallet:ensure`, `economie:wallet:credit`, `economie:politics:read`, `economie:politics:manage`, `economie:money:issue` |
| `svc-admin` | `economie-api`, `social-api`, `mission-api`, `market-api`, `inventory-api`, `universesimulator-api` | the 40 capacity roles (console d'admin — client le plus privilégié) |
| `svc-chat` | `social-api` | exactly four, read-only: `social:profile:read` (DM friendship probe), `social:group:read`, `social:corporation:read`, `social:sanctions:read` (mutes/bans) |
| `svc-npc` | `universesimulator-api` | `usim:read`, plus Keycloak admin rights on the members of group `npcs` only (FGAP v2 permission + `realm-management/query-users`, see [NPC accounts](keycloak-managed/dev/import/README.md#npc-accounts)) |

The NPCs themselves are real users of the group `npcs` (realm role `npc`), logged in
by `svc-npc` through the confidential client `npc-login` (`DIRECT_GRANT` only). NPC
users are only managed by `svc-npc`.

The 40 capability realm roles (no realm prefix). **Naming authority:
[`keycloak-managed/dev/import/README.md`](keycloak-managed/dev/import/README.md)** (the
prod/preprod realm model). In prod these are **client roles** on each `*-api`
client; dev-local declares them as **realm roles** because the Keycloak operator
(`KeycloakOIDCClient.serviceAccountRoles`) only exposes realm roles. The names
are identical, so dev ↔ prod stay interchangeable:

```text
social:profile:read  social:profile:write  social:player:write
social:corporation:read  social:corporation:write  social:group:read
social:politics:read  social:politics:write  social:sanctions:read
social:notify:write  social:reputation:write  social:standing:write  social:authorize
economie:wallet:read  economie:wallet:ensure  economie:wallet:credit  economie:wallet:debit
economie:corporation:read  economie:corporation:manage
economie:politics:read  economie:politics:manage  economie:money:issue
inventory:read  inventory:credit  inventory:transfer  inventory:hold
inventory:carried:write  inventory:corporation:manage  inventory:poi:manage
mission:read  mission:write  mission:progress  mission:complete  mission:escrow:politics
market:read  market:manage  market:settle
usim:read  usim:write  usim:deliver
```

Note the distinction: `svc-market` / `svc-inventory` / `svc-economie` are the
identities those three **services** use to *call* the economy / inventory /
social / mission APIs. The `market` / `inventory` APIs themselves are called by `svc-game`
/ `svc-admin` (audiences `market-api` / `inventory-api`), plus `svc-mission` and
`svc-market` on `inventory-api`. `svc-inventory` calls `mission-api` too —
`POST /api/internal/poi-usage`, to learn which POIs an accepted mission already
points at before it moves their geometry — so it carries `mission-api` as well and
never `inventory-api`. Likewise `svc-universesimulator` is the identity
the simulator uses to call mission / inventory / social / economie, while the
universesimulator API itself is called by `svc-game` / `svc-admin` (audience
`universesimulator-api`) and by the admin panel with user tokens.

#### Which CRD does what (verified against the deployed operator)

The operator is `keycloak-k8s-resources` @ `26.8.2`; its CRDs are:

```bash
kubectl api-resources | grep keycloak
# keycloaks, keycloakrealmimports, keycloakoidcclients, keycloaksamlclients
```

There is **no** `KeycloakUser` / `KeycloakGroup` / realm-role kind. The clients
are therefore split across two CRs by capability:

| Concern | CRD | File |
| --- | --- | --- |
| Realm roles, clients, audience mappers | `KeycloakRealmImport` | `04-realm-import.yaml` |
| Client secret (`auth.secretRef`), service-account roles (`serviceAccountRoles`) | `KeycloakOIDCClient` (v2alpha1) | `06-service-clients.yaml` |

The `KeycloakOIDCClient` controller refuses to reconcile unless the Keycloak CR
enables the `client-admin-api:v2` feature (`03-keycloak.yaml`): without it the
CRs stay `NotReady` and the `svc-*` clients keep Keycloak's auto-generated
secret, so `client_credentials` fails with `unauthorized_client`.

Two consequences worth knowing:

- **No `kcadm` Job is needed for role assignment** — `KeycloakOIDCClient` exposes
  `spec.client.serviceAccountRoles`. It is only the audience mapper (and the
  realm-level token lifespan) that `KeycloakOIDCClient` cannot express, hence the
  client is declared in both CRs: the realm import owns the mappers/scopes, the
  `KeycloakOIDCClient` owns the secret and the role bindings. A `kcadm` Job would
  be needed only if a future operator dropped `serviceAccountRoles`; it would
  then have to be idempotent (`kcadm update ...` + reconcile).
- **Per-client access-token lifespan is not exposed by either CRD.** The 300 s
  window is set at the realm level (`accessTokenLifespan: 300` in
  `04-realm-import.yaml`), currently already the case in dev-local. The
  preprod/prod realm ships from the `../services/keycloak` image and is outside
  this repository — align it there separately.

#### Secrets

Each service reads its secret from a Kubernetes Secret referenced by
`spec.client.auth.secretRef`. **Outside dev**, that Secret is created **out of
band**, one per environment, and never committed:

```bash
# Once per environment, BEFORE the KeycloakOIDCClient is reconciled:
for c in svc-game svc-market svc-inventory svc-mission svc-law svc-admin svc-economie svc-universesimulator; do
  kubectl -n keycloak create secret generic "${c}-client-secret" \
    --from-literal=secret="$(openssl rand -hex 32)"
done
```

**En dev-local**, pour que la stack soit auto-portante (mêmes valeurs en clair que
`01-db-secret.yaml` / `02-admin-secret.yaml`), les Secrets sont livrés par
`06-service-clients.yaml` (sync-wave `-1`), donc `verify-service-auth.sh` les
trouve sans étape manuelle. Les valeurs sont locales au minikube — DEV ONLY.

The **game server** stores the same values in its own per-env secret manager
(sealed-secret / external-secret / SOPS); only the client secret is needed, no
other shared secret.

#### Add a new service

1. Realm roles: add the new `*.realm` roles in `04-realm-import.yaml` (exact
   names, no `/realm` prefix).
2. Audience: declare the client in `04-realm-import.yaml` with
   `serviceAccountsEnabled: true` (browser flows off) and one
   `oidc-audience-mapper` per target API; add the target API's audience to the
   other services if needed.
3. Secret: create `<clientId>-client-secret` (key `secret`) out of band.
4. Identity: add a `KeycloakOIDCClient` in `06-service-clients.yaml`
   (`loginFlows: [SERVICE_ACCOUNT]`, `auth.secretRef`, `serviceAccountRoles`).
5. API side (outside this repo): add the clientId to `INTERNAL_SERVICE_CLIENTS`
   and, if it is a new API, set `OIDC_SERVICE_AUDIENCE`.

#### Revoke or rotate

- **Revoke**: set `spec.client.enabled: false` on the `KeycloakOIDCClient` (or
  delete the CR). New tokens stop being issued immediately; **tokens already
  issued stay valid for at most 300 s**, which is the whole point of the short
  lifespan.
- **Rotate**: re-render the Secret (`kubectl create secret ... --dry-run=client
  -o yaml | kubectl apply -f -`, or your manager's rotate command). The operator
  picks up the change via `secretRef`; the old secret is invalid on the next
  token request, and already-issued tokens again expire within 300 s.

#### Values to report to the APIs, per environment

| Env | Issuer (`OIDC_ISSUER`) |
| --- | --- |
| dev-local | `http://auth.dyingstar.local/realms/dyingstar` |
| preprod | `https://auth-preprod.dyingstar-game.com/realms/dyingstar` |
| prod | `https://auth.dyingstar-game.com/realms/dyingstar` |

`OIDC_SERVICE_AUDIENCE` is per API (`economie-api` / `social-api` /
`mission-api` / `market-api` / `inventory-api` / `universesimulator-api`), and so is
`INTERNAL_SERVICE_CLIENTS` — the allowlist of callers for **that** API
(`values-dev.yaml` / `values-preprod.yaml`, key `internalServiceClients`):

| API (`OIDC_SERVICE_AUDIENCE`) | `INTERNAL_SERVICE_CLIENTS` |
| --- | --- |
| `economie-api` | `svc-game,svc-market,svc-inventory,svc-mission,svc-admin,svc-universesimulator` |
| `social-api` | `svc-game,svc-market,svc-inventory,svc-economie,svc-mission,svc-admin,svc-chat,svc-universesimulator,svc-npc-client` |
| `inventory-api` | `svc-game,svc-admin,svc-mission,svc-market,svc-universesimulator` |
| `mission-api` | `svc-game,svc-admin,svc-universesimulator,svc-inventory` |
| `law-api` | `svc-game,svc-universesimulator` |
| `market-api` | `svc-game,svc-admin` |
| `universesimulator-api` | `svc-game,svc-admin,svc-npc,svc-npc-client` |

**A clientId absent from `INTERNAL_SERVICE_CLIENTS`
is rejected with `403 SERVICE_FORBIDDEN`**, and a token whose `aud` does not match
the API is rejected as well. The player client (`dyingstar-game`) carries
`azp = dyingstar-game`, which is never in the allowlist: player tokens are never
accepted on `/api/internal/*`.

In the charts, both values are rendered from `service-<name>/values-dev.yaml`
(`oidc.serviceAudience`, `internalServiceClients`); preprod/prod overlays set the
same two keys. Run the assertions with
[`scripts_linux/verify-service-auth.sh`](scripts_linux/verify-service-auth.sh).

### Databases (via CloudNativePG)

The dev-local stack does not let application charts declare their own PostgreSQL
anymore: databases are reconciled by the
[CloudNativePG operator](https://cloudnative-pg.io/) installed by
`argocd/dev/infra/core/cnpg-op-app.yaml` (namespace `cnpg-system`), and the consumers
point at them with `database.host` / `database.existingSecret`.

**Preprod** follows the same model: `argocd/preprod/infra/cnpg-op-app.yaml`
installs the operator on the `dyingstar` cluster, and the 6 game services +
Keycloak use CloudNativePG clusters (`service-*/database-preprod/`, or the chart's own
`templates/cnpg-cluster.yaml` for the services already in prod: resourcesdynamic, social;
`keycloak-managed/chart/templates/00-cnpg-cluster.yaml`). Preprod DB credentials are
created out-of-band (never committed), unlike the dev-local 1Gi stacks.

Each database belongs to the Application that needs it, so it travels with it:

| Cluster | Namespace | Database / owner | Manifests | ArgoCD app (project) | Consumer |
| --- | --- | --- | --- | --- | --- |
| `keycloak-db` | `keycloak` | `keycloak` | [`keycloak-managed/dev/`](keycloak-managed/dev) | `keycloak` (infra) | `Keycloak` CR (`spec.db`) |
| `resourcesdynamic-db` | `dyingstar` | `resources_dynamic` | [`service-resourcesdynamic/database/`](service-resourcesdynamic/database) | `service-resourcesdynamic` (game) | `service-resourcesdynamic` (`database.host`) |
| `economie-db` | `dyingstar` | `economie` | [`service-economie/database/`](service-economie/database) | `service-economie` (game) | `service-economie` (`database.host`) |
| `social-db` | `dyingstar` | `social` | [`service-social/database/`](service-social/database) | `service-social` (game) | `service-social` (`database.host`) |
| `mission-db` | `dyingstar` | `mission` | [`service-mission/database/`](service-mission/database) | `service-mission` (game) | `service-mission` (`database.host`) |
| `law-db` | `dyingstar` | `law` | [`service-law/database/`](service-law/database) | `service-law` (game) | `service-law` (`database.host`) |
| `market-db` | `dyingstar` | `market` | [`service-market/database/`](service-market/database) | `service-market` (game) | `service-market` (`database.host`) |
| `inventory-db` | `dyingstar` | `inventory` | [`service-inventory/database/`](service-inventory/database) | `service-inventory` (game) | `service-inventory` (`database.host`) |
| `universesimulator-db` | `dyingstar` | `universesimulator` | [`service-universesimulator/database/`](service-universesimulator/database) | `service-universesimulator` (game) | `service-universesimulator` (`database.host`) |
| `npc-db` | `dyingstar` | `npc` | [`service-npc/database/`](service-npc/database) | `service-npc` (game) | `service-npc` (`database.host`) |

`service-resourcesdynamic/database/` is a **second source** of the game
Application, not a Helm template: the chart and its database are reconciled in
one sync. `service-resourcesdynamic` is a game service, so its database is
declared in the game tree — unlike Keycloak, which is an auth platform and lives
in the infra tree. Same layout for `service-economie/database/` and
`service-social/database/`. (The `argocd/dev/{infra,game}/<set>/` directories only hold
`Application` objects: `root-<set>` scans them, so manifests must not be dropped
there.)

Conventions:

- A Cluster is named `<service>-db`; CloudNativePG then exposes the
  `<service>-db-rw` Service, which is what the consumer connects to.
- Credentials are declared in the repo next to the Cluster (DEV ONLY) and used
  twice: `bootstrap.initdb.secret` on the Cluster, and the consumer Secret
  (`database.existingSecret`). The password key is always `password`.
- Dev-local databases have a 1Gi PVC. They used to be `emptyDir` in some charts,
  so data now survives `minikube stop` — a behaviour change, not a regression.

```bash
kubectl get clusters.postgresql.cnpg.io -A              # both 1/1 Ready
kubectl get pods -n dyingstar -l cnpg.io/cluster=resourcesdynamic-db
```

**Still not on CloudNativePG** (deliberately, out of scope): `service-persistence`
(ScyllaDB), `nextcloud` + `livekit` (Redis), the `dev-shared` namespace (PostGIS
50Gi, Nextcloud PostgreSQL 10Gi — no ArgoCD), and Harbor's internal database.

### Build a Service Locally

`build-and-deploy` builds the image inside minikube's Docker daemon and patches the
running Deployment to use it (`imagePullPolicy: Never`) — no registry push, no commit.

```bash
./scripts_linux/build-and-deploy.sh                 # interactive menu listing every target
./scripts_linux/build-and-deploy.sh horizon         # a single target
./scripts_linux/build-and-deploy.sh all             # everything
./scripts_linux/update-npc-world.sh                 # everything the inhabitants need (crowd, NPCs, politics), and the world file
```

```powershell
.\scripts_windows\build-and-deploy.ps1 horizon-data
```

The targets (`godotserver`, `horizon`, `horizon-plugins`, `horizon-data`,
`resourcesdynamic`, `economie`, `social`, `persistence`, `monitoring`) are
declared in [`dev-projects.yaml`](dev-projects.yaml).

A target may declare a `hook`: `scripts_linux/hooks/<hook>.sh` (or
`scripts_windows/hooks/<hook>.ps1`) runs with `prepare` before the `docker build` and
`cleanup` after it (always, even on failure). This is where the source tweaks the CI
applies before building are replayed locally. Set `NO_CACHE=1` to build with
`docker build --no-cache` like the CI does.

### Scenarii

Couple scenarii in example, depend on what part you develop in local.

#### No develop, only test

Nothing to build: `start-dev.sh` already deploys the `develop` images from Harbor.

#### Develop godot client & server

For this case, you develop only godot, so Horizon, services... are the `develop`
version because we don't modify them.

We must modify some files to allow horizon access the godot server you run locally
(inside godot editor with `F5`):

In file `horizon/values-dev.yaml`, uncomment 3 lines, to have:

```yaml
extraEnv:
 - name: GAME_SERVER_HOST
   value: "host.minikube.internal"
```

In file `horizon/values.yaml`, comments the 3 lines in `dependsOn`, to have:

```yaml
  # - name: godotserver
  #   service: godotserver
  #   port: 8980
```

*This mean Horizon not wait godotserver pods up because we not use them in this scenario.*

In godot, in menu *Debug* -> *Customize Run Instances...*, check *enable multiple
instances* and set to 2.

The second line will be the server, define:

- *Launch arguments*: `--headless`
- *Feature Flags*: `dedicated_server`

Before running, connect Telepresence to the minikube so your local Godot server
reaches the cluster services, and intercept the `godotserver` traffic to it:

```bash
telepresence connect --namespace dyingstar
telepresence intercept godotserver --port 8980
```

When finished, run `telepresence leave godotserver` then `telepresence quit`
(details and caveats in [Develop godot server with cluster APIs (Telepresence)](#develop-godot-server-with-cluster-apis-telepresence)).

You can run with *F5* key.

In *Launch arguments*, you can append `--log-file /tmp/godot/player.log` and
`--log-file /tmp/godot/server.log` for have log files.

After start run with *F5* in godot, open *Freelens*, go in *Workloads* and *pods*, you
can delete the line starts with *horizon-*. This will restart Horizon and connect to
your Godot server. After 20 - 40 seconds, you can connect to game server from client.

#### Build the godot server image locally

To run your local godot sources as a pod in minikube (instead of the `develop` image
from Harbor, or the editor `F5` run above):

```bash
./scripts_linux/build-and-deploy.sh godotserver
GODOT_STREAM_CHANNEL=preprod ./scripts_linux/build-and-deploy.sh godotserver   # same [stream] channel as preprod
```

The `godotserver` hook replays the steps of `DyingStar/.github/workflows/build-server-preprod.yaml`
on the `../DyingStar` sources before the build, then restores the files (your uncommitted
changes are kept):

- `scenes/globals/globals.gd`: dev tools (`spawn_wheel`, `zapette`, `toggle_eva`,
  `build_chunk_skirts`) switched OFF, with the same check as the CI;
- `server.ini`: `[stream] channel` set to `GODOT_STREAM_CHANNEL` (default `dev`; the
  preprod CI uses `preprod`);
- `assets_blender/` is already excluded by `.dockerignore`, nothing to do.

The build is long (Godot import + export + `dotnet publish`, several minutes) and needs
a lot of disk space in the minikube VM.

To run several game server instances (the ArgoCD dev Application ignores `replicas`,
like the image, so this survives the reconcile; `values-dev.yaml` stays at 1):

```bash
kubectl scale deployment godotserver -n dyingstar --replicas=6
```

Every godotserver pod shares the same tile cache and prebaked collision shapes
(`sharedCache` in `godotserver/values*.yaml`): one ReadWriteMany PVC
(`godotserver-shared-cache`) is mounted with a `subPath` on
`user://tile_cache` and `user://prebaked_collision`, so a pod scaled up for
dynamic server meshing starts with what the others already streamed/baked
instead of redoing it. The PVC is `helm.sh/resource-policy: keep`: delete it by
hand to wipe the cache. On minikube the hostpath `standard` class is enough. On
the `dyingstar` cluster the only dynamic class (`local-path`) is ReadWriteOnce
only, so preprod/prod use a **static NFS PV on TrueNAS** (`sharedCache.nfs`,
same pattern as the nextcloud chart): before enabling it, create the dataset and
NFS share on TrueNAS with the settings of [nextcloud/README.md §1](nextcloud/README.md)
(Maproot = root, node subnet only) at the `sharedCache.nfs.path` of the
environment (`/mnt/storage1/dyingstar/godotserver-preprod` / `-prod`).

#### Develop godot server with cluster APIs (Telepresence)

When the local game server must call the in-cluster services (`service-mission`,
`service-economie`, `service-social`, `service-inventory`, `service-market`, on
port 3000), Telepresence gives your workstation the cluster's DNS and routes, so
the local process reaches them **by service name, exactly like a pod**. The
server config stays in cluster names (`http://service-mission:3000`, ...) — no
Traefik hostname to swap in, no per-mode divergence.

Receive-side (the cluster reaching your local instance) and send-side (your local
instance reaching the cluster) are the two directions of the *same* session: a
plain `telepresence connect` already carries both.

```bash
# Client 2.33.x, aligned with the traffic-manager chart
# (argocd/dev/infra/core/telepresence-app.yaml, targetRevision 2.33.4).
telepresence connect --namespace dyingstar

# Prove the outbound path before starting the game server.
curl -s http://service-mission:3000/api/health
curl -s http://service-economie:3000/api/health
telepresence status
```

Then start the local server as usual (editor `F5`, dedicated server). If you also
want the cluster to hit your local instance, keep the existing intercept and let
Telepresence hand you the pod env:

```bash
telepresence intercept godotserver --port 8980:8980 --env-file /tmp/godot.env
# ...
telepresence leave godotserver      # stop the intercept
telepresence quit                   # end the session
```

Caveats specific to this repo:

- **Never restart minikube while connected.** `start-dev.sh` / `start-dev.ps1`
  run `telepresence quit -s` before `minikube start`: while connected,
  Telepresence registers a `tel2-search` DNS search domain that Docker copies
  into the minikube container, which then breaks in-cluster lookups (the
  traffic-agent never becomes ready). Start minikube first, then connect.
- `*.dyingstar.local` (Keycloak, Traefik) keeps resolving through `/etc/hosts`
  and the `minikube tunnel` — independently of Telepresence. Check it during a
  session with
  `curl -s http://auth.dyingstar.local/realms/dyingstar/.well-known/openid-configuration`.
- The client must match the traffic-manager installed by ArgoCD (**2.33.x** vs
  chart `2.33.4`); a version skew shows up as connection errors.
- `telepresence/values.yaml` pins `routeController.serviceCIDRs` because the
  automatic ServiceCIDR discovery needs Kubernetes ≥ 1.33.

#### Develop Horizon

Clone [horizonserver](https://github.com/DyingStar-game/horizonserver) next to this
repository, then build the part you modified:

```bash
./scripts_linux/build-and-deploy.sh horizon           # the server itself (Horizon/ workspace)
./scripts_linux/build-and-deploy.sh horizon-plugins   # the plugins .so (ds_*/ crates)
./scripts_linux/build-and-deploy.sh horizon-data      # the ds_genericprops JSON files + .docker/plugins.toml
```

`plugins.toml` (split/merge rules, bridges, log levels…) ships in `horizon-data`, not in
the plugins image: after editing it, rebuild `horizon-data`, not `horizon-plugins`.

**NOTE**: you can mix this chapter and previous chapter if you made modifications in
godotserver and horizon in same time!

#### Develop service Resourcesdynamic

```bash
./scripts_linux/build-and-deploy.sh resourcesdynamic
```

#### Develop service Economie

```bash
./scripts_linux/build-and-deploy.sh economie
```

#### Develop service Social

```bash
./scripts_linux/build-and-deploy.sh social
```

---

## Shared Dev Services

Shared infrastructure for all developers, deployed on the main cluster.

**PostGIS** (chart `dev-services`), available via NodePort (default `30432`).
Its credentials live in a Kubernetes Secret managed outside Helm
(`postgis-auth`, keys `username` / `password`), referenced by
`postgis.auth.existingSecret`:

```bash
helm upgrade --install --kube-context=dyingstar -n dyingstar-dev-shared \
  dev-services ./dev-services -f dev-services/values-dev-shared.yaml
```

Why not a chart value: PostgreSQL only honours `POSTGRES_USER` and
`POSTGRES_PASSWORD` during the initial `initdb`. Once the PVC holds a database, a
credential regenerated by `helm upgrade` never reaches PostgreSQL — the role that
exists keeps working while the Secret quietly stops matching it, and the next
person to trust the Secret is stuck.

<details>
<summary>One-off migration of the running release</summary>

The deployed release predates this: it carries no user-supplied values and was
installed when `values.yaml` still held the real credentials, which were
sanitised in git afterwards. Copy what the cluster actually runs into the new
Secret **before** upgrading — the old chart-managed `dev-services-postgis` Secret
is pruned by the upgrade.

This is the one step that restarts the database: the credentials move from a
literal env value to a `secretKeyRef`, which is a pod-template change. Applying
`strategy: Recreate` first makes that rollout safe on a single-node cluster —
`strategy` is not part of the pod template, so the patch itself restarts nothing.

```bash
NS=dyingstar-dev-shared; KC=--context=dyingstar

# 1. What the database actually uses today
PGUSER=$(kubectl $KC -n $NS get deploy dev-services-postgis \
  -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="POSTGRES_USER")].value}')
PGPASS=$(kubectl $KC -n $NS get secret dev-services-postgis \
  -o jsonpath='{.data.password}' | base64 -d)
echo "user=$PGUSER"

# 2. The out-of-band Secret, under a NEW name (the old one belongs to Helm)
kubectl $KC -n $NS create secret generic postgis-auth \
  --from-literal=username="$PGUSER" \
  --from-literal=password="$PGPASS"

# 3. Make the coming rollout safe
kubectl $KC -n $NS patch deploy dev-services-postgis \
  --type=merge -p '{"spec":{"strategy":{"type":"Recreate","rollingUpdate":null}}}'

# 4. Upgrade — PostGIS restarts once here
helm upgrade --install --kube-context=dyingstar -n $NS \
  dev-services ./dev-services -f dev-services/values-dev-shared.yaml
kubectl $KC -n $NS rollout status deploy/dev-services-postgis --timeout=10m

# 5. Confirm the role still authenticates
kubectl $KC -n $NS exec deploy/dev-services-postgis -- \
  sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select current_user"'
```

</details>

**Nextcloud** — the 3D asset library for the modelers: files on TrueNAS over NFS,
login with a GitHub account through a Keycloak instance dedicated to this
namespace. Apart from TrueNAS, every component runs in `dyingstar-dev-shared`.

It needs secrets, a TrueNAS dataset, DNS records and a configured Keycloak realm
before the first install — the whole procedure is in
[`nextcloud/README.md`](nextcloud/README.md). In short:

```bash
# 1. Keycloak for this namespace (no player realm imported): ArgoCD,
#    argocd/preprod/infra/keycloak-dev-shared-app.yaml, once its Secrets exist

# 2. Realm, client, groups and the GitHub identity provider
GITHUB_CLIENT_ID=... GITHUB_CLIENT_SECRET=... ./nextcloud/scripts/bootstrap-keycloak.sh

# 3. Nextcloud itself
helm dependency update ./nextcloud
helm upgrade --install --kube-context=dyingstar -n dyingstar-dev-shared \
  nextcloud ./nextcloud -f nextcloud/values-dev-shared.yaml
```

| Service | URL |
|---------|-----|
| Nextcloud | `https://cloud.dev.dyingstar-game.space` |
| Keycloak (dev-shared) | `https://auth.dev.dyingstar-game.space` |

---

## Service Details

### Godot Server
- **Port**: 8980 (headless service)
- **Prod replicas**: 30

### Horizon
- **Port**: 7040 (NodePort)
- **Prod NodePort**: 30000, Preprod NodePort: 30100
- **High CPU** — requires 20+ cores in production

### Service Resources Dynamic
- **Ports**: 3001 (HTTP API), 9200 (WebSocket)
- **Database**: CloudNativePG in dev-local, bundled PostgreSQL in preprod/prod
  (the chart only sets `postgresql.enabled: false` for dev — see
  [Databases (dev-local)](#databases-dev-local-via-cloudnativepg))
- Environment variable `DATABASE_URL` is auto-configured from chart values

### Service Economie
- **Ports**: 3000 (HTTP API), 9200 (WebSocket). No `PORT` env var is injected:
  `service.port` must stay equal to the app's own default
- **Database**: CloudNativePG `economie-db` everywhere: `service-economie/database/`
  in dev-local, `templates/cnpg-cluster.yaml` (`cnpg.enabled`) in preprod and prod
  (see [Databases (dev-local)](#databases-dev-local-via-cloudnativepg))
- **Dev hostname**: `service.dyingstar.local/economie` (shared Traefik
  HTTPRoute, `/economie` prefix stripped by a `URLRewrite` filter)
- **Preprod hostname**: `services-preprod.dyingstar-game.space/economie` (same
  path-prefix + URLRewrite model)
- **Caller**: `svc-game`, `svc-market`, `svc-inventory`, `svc-mission`,
  `svc-admin` and `svc-universesimulator` are allow-listed on `/api/internal/*`
  (`internalServiceClients`), with `OIDC_SERVICE_AUDIENCE=economie-api`
- **Calls out** as the `svc-economie` Keycloak service account (client_credentials,
  audience `social-api`): `SOCIAL_API_URL` to resolve corporation/group
  membership. The client secret is read from the Secret
  `service-economie-economie-client` (key `secret`), created by the chart in dev
  from `serviceClient.clientSecret`; it must equal `svc-economie-client-secret`
  in `keycloak-managed/dev/06-service-clients.yaml`
- **Env**: `POSTGRES_*` and `DATABASE_URL` are generated by the Deployment
  template from `database`; `OIDC_ISSUER` / `INTERNAL_SERVICE_CLIENTS` /
  `SOCIAL_*` come from the per-environment `oidc` / `internalServiceClients` /
  `social` + `serviceClient` blocks; `INTERNAL_API_KEY` is read from the Secret
  `service-economie-internal-key`, created by the chart in dev from
  `internalApiKey.key`; the rest (`NODE_ENV`, `CORS_ORIGIN`,
  `AUTH_DEV_BYPASS`, `ECONOMY_*`) lives in `env` in `values.yaml`

### Service Social
- **Ports**: 3000 (HTTP API), 9200 (WebSocket). No `PORT` env var is injected:
  `service.port` must stay equal to the app's own default
- **Database**: CloudNativePG `social-db` in dev-local and preprod
  (`service-social/database/` / `database-preprod/`), bundled PostgreSQL in
  prod (the chart only sets `postgresql.enabled: false` for dev/preprod — see
  [Databases (dev-local)](#databases-dev-local-via-cloudnativepg))
- **Dev hostname**: `service.dyingstar.local/social` (shared Traefik
  HTTPRoute, `/social` prefix stripped by a `URLRewrite` filter)
- **Preprod hostname**: `services-preprod.dyingstar-game.space/social` (same
  path-prefix + URLRewrite model)
- **Caller**: `svc-game`, `svc-market`, `svc-inventory`, `svc-economie`,
  `svc-mission`, `svc-admin` and `svc-universesimulator` are allow-listed on
  `/api/internal/*` (`internalServiceClients`), with
  `OIDC_SERVICE_AUDIENCE=social-api`
- **Calls out**: nothing — `service-social` has no `serviceClient` block
- **Env**: `POSTGRES_*` and `DATABASE_URL` are generated by the Deployment
  template from `database`; `OIDC_ISSUER` / `INTERNAL_SERVICE_CLIENTS` come from
  the per-environment `oidc` / `internalServiceClients` blocks;
  `INTERNAL_API_KEY` is read from the Secret
  `service-social-internal-key`, created by the chart in dev from
  `internalApiKey.key`; the rest (`NODE_ENV`, `CORS_ORIGIN`, `AUTH_DEV_BYPASS`,
  `REPUTATION_*`) lives in `env` in `values.yaml`

### Service Mission
- **Ports**: 3000 (HTTP API), 9200 (WebSocket). Unlike economie/social, the
  service reads `PORT` itself, so the chart injects `PORT={{ .Values.service.port }}`
- **Database**: CloudNativePG `mission-db` everywhere: `service-mission/database/`
  in dev-local, `templates/cnpg-cluster.yaml` (`cnpg.enabled`) in preprod and prod
  (see [Databases (dev-local)](#databases-dev-local-via-cloudnativepg))
- **Dev hostname**: `service.dyingstar.local/mission` (shared Traefik
  HTTPRoute, `/mission` prefix stripped by a `URLRewrite` filter)
- **Preprod hostname**: `services-preprod.dyingstar-game.space/mission` (same
  path-prefix + URLRewrite model)
- **Caller**: the game server (`svc-game`), the admin console (`svc-admin`)
  and the universe simulator (`svc-universesimulator`, supply missions escrowed
  on the federation treasury) are allow-listed on `/api/internal/*`
  (`internalServiceClients`), with `OIDC_SERVICE_AUDIENCE=mission-api`; the
  inventory service (`svc-inventory`) joins that list for
  `POST /api/internal/poi-usage` (POIs an accepted mission already points at)
- **Calls out** as the `svc-mission` Keycloak service account (client_credentials,
  audience `economie-api` + `social-api` + `inventory-api`): `ECONOMY_API_URL` to
  pay rewards, `SOCIAL_API_URL` to verify corporation/group membership and
  reputation, and `INVENTORY_API_URL` to check `owns_items` / `deliver_material`
  objectives. The client secret is read
  from the Secret `service-mission-mission-client` (key `secret`), created by the
  chart in dev from `serviceClient.clientSecret`; it must equal
  `svc-mission-client-secret` in `keycloak-managed/dev/06-service-clients.yaml`
- **Env**: `POSTGRES_*` / `DATABASE_URL`, `OIDC_*`, `INTERNAL_SERVICE_CLIENTS`,
  `ECONOMY_*`, `SOCIAL_*`, `INVENTORY_*` and `PORT` are rendered by the
  Deployment template; `INTERNAL_API_KEY` / `ECONOMY_INTERNAL_API_KEY` /
  `SOCIAL_INTERNAL_API_KEY` / `INVENTORY_INTERNAL_API_KEY` come from the Secret
  `service-mission-internal-key`; the rest (`NODE_ENV`, `CORS_ORIGIN`,
  `AUTH_DEV_BYPASS`, `INTERNAL_DEV_BYPASS`, `MISSION_*`) lives in `env` in
  `values.yaml`

### Service Law
- **Port**: 3000 (HTTP API)
- **Database**: CloudNativePG `law-db`: `service-law/database/` in dev-local,
  `templates/cnpg-cluster.yaml` (`cnpg.enabled`) in preprod. Not in prod yet
- **Hostnames**: `services.dyingstar.local/law`,
  `services-preprod.dyingstar-game.space/law` (prefix stripped)
- **Callers** on `/api/internal/*` (audience `law-api`): `svc-game` (`law:read`,
  `law:report`) and `svc-universesimulator` (`law:jurisdiction:write`,
  `law:report`). The admin panel calls `/api/admin/*` with the signed-in user's
  token: `narrator` writes laws on trial, `narration_lead` puts them in force
- **Calls out** as `svc-law`, to economie (fines, refunds, treasury) and social
  (standing, notifications, memberships). Its secret is read from
  `service-law-law-client` (key `secret`), which must equal
  `svc-law-client-secret`
- **Preprod, once, before the merge**: create `law-db-auth`
  (`username`/`password`), `svc-law-client-secret` and `service-law-law-client`
- **Damage fines**: `service-universesimulator` hands them over when its
  `law.apiUrl` is set (dev only for now). Write the law on damage in the panel
  **first**: without a law, nobody is fined

### Service Market
- **Ports**: 3000 (HTTP API), 9200 (WebSocket). No `PORT` env var is injected:
  `service.port` must stay equal to the app's own default
- **Database**: CloudNativePG `market-db` everywhere: `service-market/database/`
  in dev-local, `templates/cnpg-cluster.yaml` (`cnpg.enabled`) in preprod and prod
  (see [Databases (dev-local)](#databases-dev-local-via-cloudnativepg))
- **Dev hostname**: `service.dyingstar.local/market` (shared Traefik
  HTTPRoute, `/market` prefix stripped by a `URLRewrite` filter)
- **Preprod hostname**: `services-preprod.dyingstar-game.space/market` (same
  path-prefix + URLRewrite model)
- **Caller**: the game server (`svc-game`) and the admin console (`svc-admin`)
  are allow-listed on `/api/internal/*` (`internalServiceClients`), with
  `OIDC_SERVICE_AUDIENCE=market-api`
- **Calls out** as the `svc-market` Keycloak service account (client_credentials,
  audience `economie-api` + `inventory-api` + `social-api`): `ECONOMY_API_URL` to
  debit/credit wallets, `INVENTORY_API_URL` to escrow/hold the items backing open
  orders, `SOCIAL_API_URL` to resolve corporation membership. The client
  secret is read from the Secret `service-market-market-client` (key `secret`),
  created by the chart in dev from `serviceClient.clientSecret`; it must equal
  `svc-market-client-secret` in `keycloak-managed/dev/06-service-clients.yaml`
- **Env**: `POSTGRES_*` / `DATABASE_URL`, `OIDC_*`, `INTERNAL_SERVICE_CLIENTS`,
  `ECONOMY_*`, `INVENTORY_*` and `SOCIAL_*` are rendered by the Deployment
  template; `INTERNAL_API_KEY` / `ECONOMY_INTERNAL_API_KEY` /
  `INVENTORY_INTERNAL_API_KEY` / `SOCIAL_INTERNAL_API_KEY` come from the Secret
  `service-market-internal-key`; the rest (`NODE_ENV`, `CORS_ORIGIN`,
  `AUTH_DEV_BYPASS`) lives in `env` in `values.yaml`

### Service Inventory
- **Ports**: 3000 (HTTP API), 9200 (WebSocket). No `PORT` env var is injected:
  `service.port` must stay equal to the app's own default
- **Database**: CloudNativePG `inventory-db` everywhere: `service-inventory/database/`
  in dev-local, `templates/cnpg-cluster.yaml` (`cnpg.enabled`) in preprod and prod
  (see [Databases (dev-local)](#databases-dev-local-via-cloudnativepg))
- **Dev hostname**: `service.dyingstar.local/inventory` (shared Traefik
  HTTPRoute, `/inventory` prefix stripped by a `URLRewrite` filter)
- **Preprod hostname**: `services-preprod.dyingstar-game.space/inventory` (same
  path-prefix + URLRewrite model)
- **Caller**: the game server (`svc-game`), the admin console (`svc-admin`),
  the mission service (`svc-mission`, for `owns_items` / `deliver_material`
  objectives), the market service (`svc-market`, order escrow) and the
  universe simulator (`svc-universesimulator`, warehouse stocks) are
  allow-listed on `/api/internal/*` (`internalServiceClients`), with
  `OIDC_SERVICE_AUDIENCE=inventory-api`
- **Calls out** as the `svc-inventory` Keycloak service account
  (client_credentials, audience `economie-api` + `social-api` + `mission-api`):
  `ECONOMY_API_URL` to debit/credit wallets, `SOCIAL_API_URL` to resolve
  corporation membership, and `MISSION_API_URL` for
  `POST /api/internal/poi-usage` — asked before a POI's geometry moves, since a
  destination an accepted mission points at is locked (`400 POI_IN_USE`).
  The client secret is read from the Secret
  `service-inventory-inventory-client` (key `secret`), created by the chart in dev
  from `serviceClient.clientSecret`; it must equal `svc-inventory-client-secret`
  in `keycloak-managed/dev/06-service-clients.yaml`
- **Env**: `POSTGRES_*` / `DATABASE_URL`, `OIDC_*`, `INTERNAL_SERVICE_CLIENTS`,
  `ECONOMY_*`, `SOCIAL_*` and `MISSION_*` are rendered by the Deployment template;
  `INTERNAL_API_KEY` / `ECONOMY_INTERNAL_API_KEY` / `SOCIAL_INTERNAL_API_KEY` /
  `MISSION_INTERNAL_API_KEY` come from the Secret
  `service-inventory-internal-key`; the rest (`NODE_ENV`,
  `CORS_ORIGIN`, `AUTH_DEV_BYPASS`) lives in `env` in `values.yaml`

### Service Universesimulator
- **Port**: 9600 (HTTP API, Rust/axum); the chart injects
  `BIND=0.0.0.0:{{ .Values.service.port }}`. Probes on `GET /healthz`
- **Database**: CloudNativePG `universesimulator-db` everywhere:
  `service-universesimulator/database/` in dev-local, `templates/cnpg-cluster.yaml`
  (`cnpg.enabled`) in preprod and prod. Migrations run at startup
- **Dev hostname**: `services.dyingstar.local/universesimulator` (shared Traefik
  HTTPRoute, `/universesimulator` prefix stripped by a `URLRewrite` filter)
- **Preprod hostname**: `services-preprod.dyingstar-game.space/universesimulator`
  (same path-prefix + URLRewrite model)
- **Caller**: the game server (`svc-game`: `usim:read`, `usim:deliver`) and the
  admin console (`svc-admin`) are allow-listed on `/api/internal/*`
  (`internalServiceClients`), with `OIDC_SERVICE_AUDIENCE=universesimulator-api`;
  the admin panel calls `/api/admin/*` with user tokens (`admin` / `supervisor`)
- **Calls out** as the `svc-universesimulator` Keycloak service account
  (client_credentials, audience `mission-api` + `inventory-api` + `social-api` +
  `economie-api`): `MISSION_API_URL`, `INVENTORY_API_URL`, `SOCIAL_API_URL`,
  `ECONOMIE_API_URL`, plus `PERSISTENCE_API_URL` (`service-persistence:3001`, no
  auth). The client secret is read from the Secret
  `service-universesimulator-universesimulator-client` (key `secret`), created
  by the chart in dev from `serviceClient.clientSecret`; it must equal
  `svc-universesimulator-client-secret` in
  `keycloak-managed/dev/06-service-clients.yaml`
- **Env**: `POSTGRES_*` / `DATABASE_URL`, `BIND`, `OIDC_*`,
  `INTERNAL_SERVICE_CLIENTS`, `EXTERNAL_MODE`, `SERVICE_CLIENT_*`, `*_API_URL`
  and `PERSISTENCE_VALIDATE` are rendered by the Deployment template; the rest
  (`APP_ENV=production`, `RUST_LOG`, `AUTH_DEV_BYPASS`, `INTERNAL_DEV_BYPASS`,
  `SIM_*`, `HTTP_TIMEOUT_MS`) lives in `env` in `values.yaml`. No
  `X-Internal-Key` Secret: the dev bypasses are refused with `APP_ENV=production`

### Service Npc
- **Port**: 9400 (admin REST API, Rust/axum), internal only — no Ingress /
  HTTPRoute; the chart injects `ADMIN_BIND=0.0.0.0:{{ .Values.service.port }}`.
  Probes on `GET /healthz`. The admin panel reaches it at
  `http://service-npc:9400` (`NPC_URL`, `dyingstar-admin` `services.npcUrl`)
- **Single pod**: `replicas: 1`, `strategy: Recreate`, no HPA — two pods would
  log the same NPCs into Horizon
- **Scheduling (preprod/prod)**: pinned on `dyingstarnode2` (`nodeSelector` +
  Harbor's tolerations, overridable in values), like its database
- **Database**: CloudNativePG `npc-db` in dev-local and preprod
  (`service-npc/database/` / `database-preprod/`, the latter pinned on node 2
  through `spec.affinity`). `DATABASE_URL` is built from the `npc-db-auth`
  Secret (keep its password URL-safe)
- **Keycloak**: the NPCs are real users of group `npcs`. `svc-npc`
  (`SERVICE_CLIENT_*`) manages them through the admin API and reads the
  universe simulator (`usim:read`); `npc-login` (`NPC_LOGIN_CLIENT_*`) logs each
  NPC in by direct grant. `KEYCLOAK_URL` is the in-cluster Service (`keycloak`
  in preprod, `keycloak.keycloak.svc` in dev-local). See
  [NPC accounts](keycloak-managed/dev/import/README.md#npc-accounts)
- **Secrets**: dev — created by the chart (`serviceClient` / `npcLogin` /
  `passwordKey` in `values-dev.yaml`, matching `keycloak-managed/dev/06-service-clients.yaml`);
  preprod — `svc-npc-client-secret` and `npc-login-client-secret` are read as is
  (same namespace as the Keycloak CR), `service-npc-password-key` (key `key`,
  `openssl rand -base64 32`) and `npc-db-auth` are created out of band
  ([`keycloak-managed/chart/README.md`](keycloak-managed/chart/README.md))
- **Calls out**: `HORIZON_URL=ws://horizon:7040`,
  `UNIVERSESIMULATOR_URL=http://service-universesimulator:9600`,
  `RESOURCES_DYNAMIC_HTTP=http://service-resourcesdynamic:3001`

### Service Persistence
- **Port**: 9100 (WebSocket, Rust)
- **Database**: Bundled ScyllaDB 6.2 (CQL port 9042) with `PasswordAuthenticator`
- Environment variables `SCYLLA_NODES` (as `host:port`), `SCYLLA_KEYSPACE`, `SCYLLA_USERNAME`, `SCYLLA_PASSWORD` are auto-configured from chart values
- Dev-local: ScyllaDB runs with `--developer-mode 1 --smp 1` (no PVC — emptyDir); prod/preprod use a PVC (10Gi/2Gi)
- **Important**: change the default `cassandra` superuser password in prod/preprod after first deploy via CQL:
  ```sql
  ALTER USER cassandra WITH PASSWORD '<new-strong-password>';
  ```

### Keycloak
- **Preprod and prod** run the **Keycloak Operator** (same model as dev-local)
  with one shared chart, [`keycloak-managed/chart/`](keycloak-managed/chart)
  (`values-preprod.yaml` / `values-prod.yaml`), deployed by
  `argocd/{preprod,prod}/infra/keycloak-app.yaml`. The operator runs
  **cluster-wide** (upstream source `kubernetes/cluster-wide`, namespace
  `keycloak-operator`) and reconciles the `Keycloak` CR of the game namespace
  (`dyingstar-preprod` / `dyingstar-prod`), each with its own CNPG cluster and realm.
- **Dev-shared** keeps the Helm chart `keycloak/` (§ Keycloak (dev-shared instance)).
- **Ports**: 8080 (HTTP), 9000 (management/health/metrics)
- **Database**: CloudNativePG `keycloak-db` (preprod, prod)
- **Hostnames**: `auth.dyingstar-game.com` (prod), `auth-preprod.dyingstar-game.com` (preprod), `auth.dev.dyingstar-game.space` (dev-shared), NodePort `30180` (dev-local)
- **Realm**: `dyingstar`
- **Discord IdP** is registered/updated by a `kcadm.sh` job (`bootstrap-discord-idp.sh`, shipped in `../services/keycloak`), run as an ArgoCD PostSync Job. One Discord application per environment; OAuth callback URLs:
  - prod:    `https://auth.dyingstar-game.com/realms/dyingstar/broker/discord/endpoint`
  - preprod: `https://auth-preprod.dyingstar-game.com/realms/dyingstar/broker/discord/endpoint`
  - local:   `http://<minikube-ip>:30180/realms/dyingstar/broker/discord/endpoint`
- **Required Secrets** (out-of-band in the game namespace, never committed):
  `keycloak-bootstrap-user`, `keycloak-admin`, `keycloak-db-secret`,
  `keycloak-discord`, `svc-*-client-secret` (one per `svc-*`, `svc-npc` included),
  `dyingstar-admin-client-secret`, `npc-login-client-secret`. Commands in
  [`keycloak-managed/chart/README.md`](keycloak-managed/chart/README.md).
- **Required Secrets** for the game services in **preprod**, namespace `dyingstar-preprod` (out-of-band,
  the charts never create them because `serviceClient.create` /
  `internalApiKey.create` stay `false`):
  - `service-{economie,inventory,mission,market,universesimulator}-*-client` (key `secret`) — the
    same value as the matching `svc-*-client-secret` in `dyingstar-preprod`
  - `service-{economie,social,inventory,market,mission}-internal-key` (key
    `INTERNAL_API_KEY`) — one **shared** `X-Internal-Key` value for all five
    services

### Nextcloud (dev-shared only)
- **Chart**: umbrella over the official `nextcloud/nextcloud` chart, plus this repo's own PostgreSQL, Redis, TrueNAS PV and nightly `pg_dump` CronJob
- **Hostname**: `cloud.dev.dyingstar-game.space`, exposed through the Traefik Gateway listener `nextcloud`
- **Storage**: static NFS PersistentVolume on TrueNAS — ZFS periodic snapshots are the backup
- **Auth**: `user_oidc` → the dev-shared Keycloak, realm `dyingstar-studio` → GitHub identity provider; write access = membership of the `ds-modelers` Keycloak group
- **Required Secrets** in `dyingstar-dev-shared`: `nextcloud-admin`, `nextcloud-postgresql`, `nextcloud-redis`, `nextcloud-oidc`
- Full setup guide: [`nextcloud/README.md`](nextcloud/README.md)

### Database backups (preprod + dev-shared PostGIS)
- **Chart**: `db-backup/` — CronJobs at **19:30 Europe/Paris** writing to the TrueNAS dataset `storage1/dyingstar/db-backups` (static NFS PV), snapshotted by ZFS at 20:00
- **Preprod** (ArgoCD `argocd/preprod/infra/db-backup-app.yaml`): `pg_dump -Fc` of the 9 CNPG clusters + `service-resourcesdynamic-postgresql`, and a `nodetool snapshot` tarball of ScyllaDB keyspace `dyingstar`
- **Dev-shared** (ArgoCD `argocd/preprod/infra/db-backup-dev-shared-app.yaml`, `values-dev-shared.yaml`): PostGIS `planets` + roles, and the dev-shared Keycloak's database
- No new Secret: reuses the existing database credentials. Adding a CNPG cluster = adding a target in `db-backup/values-preprod.yaml`
- TrueNAS setup and restore procedures: [`db-backup/README.md`](db-backup/README.md)

### Keycloak (preprod, prod) — NetworkPolicies
- `keycloak-managed/chart/templates/10-network-policies.yaml`: the server takes HTTP only from Traefik, the Keycloak operator, the bootstrap Jobs (07, 08) and service-npc; its management port only from the operator, Traefik and Alloy (`observability` at home, `k8s-monitoring` in prod). Its CNPG database takes connections only from Keycloak (server and realm import), db-backup, its own instances and the CNPG operator.
- **A new component calling `keycloak:8080` in-cluster must be added there**; going through the public URL (`https://auth[-preprod].dyingstar-game.com`, via Traefik) needs nothing.

### Keycloak (dev-shared instance)
- **Deployed by ArgoCD**: `argocd/preprod/infra/keycloak-dev-shared-app.yaml` (Helm release `keycloak`, no pruning) — no more `helm upgrade` by hand. When it first takes the hand-made release over, delete that release's records: `kubectl --context=dyingstar -n dyingstar-dev-shared delete secret -l owner=helm,name=keycloak`
- **Values**: `keycloak/values-dev-shared.yaml` — DyingStar image, like prod/preprod (for its Discord provider), but `start` instead of `start --optimized --import-realm`: the `dyingstar` players' realm baked in the image is never imported here, and the chart's Discord Job is off
- **Hostname**: `auth.dev.dyingstar-game.space`, Traefik Gateway listener `keycloakdev`
- **Realms** (contributors only, never players):
  - `dyingstar-studio`, created by `nextcloud/scripts/bootstrap-keycloak.sh` (GitHub IdP, `nextcloud` client, groups `ds-modelers` / `ds-viewers`)
  - `dyingstar-tools`, set after each sync by the chart's Job (`toolsRealm`, `keycloak/files/bootstrap-tools-realm.sh`): Discord IdP, public client `dyingstar-editor` with sign-in by code for the Godot editor's Asset TurnTable, realm roles `asset-reviewer` (read + write) and `asset-viewer` (read) given by hand. service-social takes its tokens on `/api/asset-reviews/history` and `POST /api/asset-reviews` only (`assetReviews.oidcIssuer`); no game service takes them (another issuer). Discord application redirect: `https://auth.dev.dyingstar-game.space/realms/dyingstar-tools/broker/discord/endpoint`
- **Hardening** (`keycloak/values-dev-shared.yaml`), since Nextcloud and PostGIS share its namespace: NetworkPolicies (server only from the `traefik` namespace and its own bootstrap Jobs, so the in-cluster Service no longer skips the `/admin` IP allow-list; PostgreSQL only from the server and the nightly backup), unprivileged pod (uid 1000, no privilege escalation, no capability, RuntimeDefault seccomp), database in the nightly backup, login and admin events on the tools realm (90 days)
- **Required Secrets** (out of band): `keycloak-admin` — keys `KEYCLOAK_ADMIN`, `KEYCLOAK_ADMIN_PASSWORD`; `keycloak-db` — key `password`; `keycloak-discord` — keys `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`
- Entirely independent from the prod/preprod Keycloak instances — different namespace, database, admin account and realms

> **One-off migration for every existing `keycloak` release.** The chart used to
> select its server pods on `app.kubernetes.io/name` + `instance` only — labels
> the bundled PostgreSQL Deployment and the Discord bootstrap Job also carry, so
> the `keycloak` Service load-balanced part of its HTTP traffic onto PostgreSQL.
> The fix adds `app.kubernetes.io/component: server` to the selector.
>
> **Do not just run `helm upgrade`.** Helm applies a Service before a Deployment:
> the Service would start requiring `component: server`, which the running pods do
> not carry yet, dropping its endpoints to zero — and the Deployment patch that
> would fix them fails right after, because `spec.selector` is immutable. Without
> `--atomic` nothing rolls back, so Keycloak ends up unreachable.
>
> The `repository_dispatch` workflows only run `kubectl rollout restart`, never
> `helm upgrade`, so merging the chart change does not trigger this on its own.
>
> Delete the Deployment first (≈1-3 min of downtime while the new pod imports the
> realm):
>
> ```bash
> kubectl --context=dyingstar -n <namespace> delete deploy keycloak
> helm upgrade --install --kube-context=dyingstar -n <namespace> \
>   keycloak ./keycloak -f keycloak/values-<env>.yaml
> kubectl --context=dyingstar -n <namespace> rollout status deploy/keycloak --timeout=10m
> ```
>
> Or, with no downtime, label the running server pod first so the new Service
> selector keeps matching it, and let the old ReplicaSet serve during the switch.
> The `!app.kubernetes.io/component` clause is what keeps PostgreSQL out of it:
>
> ```bash
> kubectl --context=dyingstar -n <namespace> label pod \
>   -l 'app.kubernetes.io/name=keycloak,app.kubernetes.io/instance=keycloak,!app.kubernetes.io/component' \
>   app.kubernetes.io/component=server
> kubectl --context=dyingstar -n <namespace> delete deploy keycloak --cascade=orphan
> helm upgrade --install --kube-context=dyingstar -n <namespace> \
>   keycloak ./keycloak -f keycloak/values-<env>.yaml
> # then drop the orphaned ReplicaSet once the new pod is Ready
> kubectl --context=dyingstar -n <namespace> get rs -l app.kubernetes.io/name=keycloak
> ```
>
> The database is a separate Deployment with its own PVC and is not affected.

> **Rollout strategy on the bundled databases.** `keycloak`, `dev-services`
> (PostGIS), `service-resourcesdynamic` and `livekit` (Redis) declared their
> stateful Deployment with the default `RollingUpdate`. That starts the new pod
> before stopping the old one, and on a single-node cluster both mount the same
> ReadWriteOnce PVC — two engines writing one data directory, which corrupts it
> (`PANIC: could not locate a valid checkpoint record`). All four now declare
> `strategy: Recreate`, as `service-persistence` already did.
>
> `strategy` is a mutable field and is not part of the pod template, so applying
> the fix triggers no rollout. Run a plain `helm upgrade` on each release
> **before** the next change to its pod template.

---

## GitHub Secrets

| Secret | Purpose |
|--------|---------|
| `KUBE_CONFIG` | Base64-encoded kubeconfig for the target cluster (its server address is replaced by `https://kubernetes.default.svc`) |

Service repos also need a `KUBERNETES_REPO_TOKEN` (GitHub PAT) to trigger `repository_dispatch`.

## Create token for trigger github actions for deploy develop / pre-prod

**This part is for repository admin, becasue the token is only for 1 year, need to renew and so configure again on same way!**

`KUBERNETES_REPO_TOKEN` is a **GitHub Personal Access Token (PAT)** that allows the service repo to trigger `repository_dispatch` on the kubernetes repo.

### How to create it

1. Go to **GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens**
2. Click **Generate new token**
3. Set:
   - **Token name**: e.g. `deploy-preprod-dispatch`
   - **Expiration**: your preference
   - **Resource owner**: your org (the one owning the kubernetes repo)
   - **Repository access**: select **Only select repositories** → pick the **kubernetes** repo
   - **Permissions → Repository permissions**:
     - **Contents**: Read
     - **Metadata**: Read (auto-selected)
4. Generate and copy the token
5. Add it as an **organization-level secret** named `KUBERNETES_REPO_TOKEN` (Settings → Secrets and variables → Actions → Organization secrets)

The `peter-evans/repository-dispatch` action in build-preprod.yaml uses this token to POST the `deploy-preprod` event to the kubernetes repo's API.

## Observability

See [OBSERVABILITY.md](OBSERVABILITY.md): pipeline, what is scraped, dashboards and the rules (bounded labels, opt-in exporters, dev is frugal).
