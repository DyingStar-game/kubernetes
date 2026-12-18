# Zabbix

Le serveur Zabbix est hors des clusters : https://monitoring.dyingstar-game.com (Zabbix 7.4). La page de statut publique est https://status.dyingstar-game.com (Cachet 3).

| Fichier | Rôle |
| --- | --- |
| `Chart.yaml`, `values*.yaml` | Chart parapluie : proxy Zabbix in-cluster. En prod, déployé par Argo CD (`argocd/prod/observability/zabbix-app.yaml`), sans Agent2. En preprod, release Helm manuelle `zabbix-preprod` (namespace `monitoring`), avec Agent2 |
| `horizon-zabbix-template.xml` | Template des métriques métier Horizon (via le proxy in-cluster) |
| `keycloak-zabbix-template.yaml` | Templates « DyingStar Keycloak » et « DyingStar Keycloak Traefik nodes » : supervision externe de Keycloak |
| `game-services-zabbix-template.yaml` | Templates « DyingStar game public endpoints » et « DyingStar game services internal » : supervision des services de jeu |
| `cachet-webhook.js` | Script du media type webhook « Cachet » |
| `apply-status.py` | Applique toute la page de statut (composants Cachet, templates, hôtes, webhook, action) par les API Zabbix et Cachet (idempotent) |

## Page de statut : Zabbix → Cachet

Chaque composant Cachet correspond à un tag `cachet_component=<id du composant Cachet>` sur les problèmes Zabbix. Le tag vient :
- soit de l'hôte, quand tout l'hôte alimente un seul composant (Keycloak) ;
- soit de chaque trigger, avec pour valeur une macro d'hôte `{$CACHET_<COMPOSANT>}`, quand un hôte alimente plusieurs composants (services de jeu). Une macro vide veut dire « pas de mise à jour Cachet » : le webhook ignore l'événement.

1. L'action « Cachet status page » s'applique aux événements de trigger qui portent ce tag. Elle se déclenche sur un problème, une résolution ou une mise à jour (fermeture manuelle, changement de sévérité). Elle envoie un message à l'utilisateur `cachet-bot` par le media type « Cachet ».
2. Le webhook (`cachet-webhook.js`) ne se fie pas à l'événement reçu. Il relit avec l'API Zabbix tous les **problèmes encore ouverts** qui portent ce tag, en utilisant le jeton en lecture seule de `cachet-bot`. Il prend la pire sévérité, puis appelle `PUT /api/components/<id>` :

   | Pire problème ouvert | Statut Cachet |
   | --- | --- |
   | aucun | 1 Operational |
   | Warning ou moins | 2 Performance issues |
   | Average | 3 Partial outage |
   | High, Disaster | 4 Major outage |

Comme l'état est recalculé à chaque événement, deux cas sont couverts :
- une aggravation (un node en panne, puis tout le service) passe le composant en « Major outage » ;
- quand deux problèmes se chevauchent, résoudre le premier ne remet pas le composant en « Operational ».

Les services Zabbix ne conviennent pas ici. Un service n'émet qu'un événement par panne, avec la sévérité du début : une aggravation ne le met pas à jour (testé le 2026-12-07).

Pour corriger à la main une fausse alerte : fermer le problème (les triggers ont `manual_close`). La fermeture relance le webhook.

### Nombre de joueurs (métriques Cachet)

La page de statut affiche aussi un graphique du nombre de joueurs connectés, par environnement : métrique Cachet 1 « Production » et 2 « Testing (preprod) ».

- L'item `horizon.players_connected.cachet` du template « DyingStar Horizon » dépend de `horizon.players_connected`. À chaque valeur (toutes les 30 s), son script JavaScript fait un `POST /api/metrics/<id>/points/`.
- L'id de la métrique vient de la macro d'hôte `{$CACHET_METRIC_PLAYERS_ID}` (vide : rien n'est envoyé). Le jeton vient de la macro secrète `{$CACHET_API_TOKEN}`, lue dans `~/.config/dyingstar/cachet-metrics-token`.
- Le script tourne sur le proxy de l'hôte (`game-*-internal`) : le proxy doit pouvoir joindre `status.dyingstar-game.com` en HTTPS.
- Si Cachet refuse un point, l'item passe en *not supported* avec le code HTTP. Aucun trigger : un graphique en retard n'empêche pas de jouer.
- Jusqu'au 2026-12-19, la preprod avait un item fait à la main (`cachet.push.players.connected.push`) ; le script le supprime (`LEGACY_ITEMS`).

### Keycloak (composant « Authentification »)

| Hôte Zabbix | URL | Templates | Composant Cachet |
| --- | --- | --- | --- |
| `keycloak-prod` | https://auth.dyingstar-game.com | les deux | « Authentification », groupe « Production servers » |
| `keycloak-preprod` | https://auth-preprod.dyingstar-game.com | « DyingStar Keycloak » | « Authentification » (id 4), groupe « Testing (preprod) servers » |

C'est le serveur Zabbix lui-même qui interroge ces URL, sans proxy : on voit donc le service depuis l'extérieur, comme un joueur.

- **Santé.** `{$KC_URL}/health/ready` doit répondre `UP`, ce qui inclut le check de la base. Sinon, trigger **High**.
  - Cette URL est l'interface de management de Keycloak (port 9000).
  - Elle n'est publiée qu'à l'IP de Zabbix, 94.76.229.155, et à la maison, par le Middleware partagé `monitoring-allowlist` (liste `monitoring` de `ip-allowlists/values-<env>.yaml`).
  - **Si le serveur Zabbix change d'IP, il faut mettre à jour la liste `monitoring` des deux clusters** (`ip-allowlists/values-preprod.yaml` et `values-prod.yaml`).
- **Réponse publique.** La découverte OIDC `{$KC_URL}/realms/dyingstar/.well-known/openid-configuration`, avec vérification du certificat, doit annoncer l'issuer attendu. Sinon, trigger **High**.
- **Nodes Traefik (prod seulement).** La même découverte, demandée à chacun des deux nodes (IP directe, en-tête `Host`). Si un node ne la sert pas, trigger **Average** : en DNS round-robin, la moitié des clients échouent.

Quand une requête échoue (connexion, TLS, 403…), l'item prend une valeur d'erreur (`UNREACHABLE` ou `BAD_RESPONSE`) au lieu de devenir *unsupported*. Les triggers le voient donc comme une panne.

### Appliquer ou réappliquer

Il faut trois jetons, rangés dans des fichiers locaux hors du dépôt (`chmod 600`) :

| Fichier | Contenu |
| --- | --- |
| `~/.config/dyingstar/zabbix-token` | Jeton d'API Zabbix (Users → API tokens) d'un utilisateur Super admin |
| `~/.config/dyingstar/cachet-token` | Jeton d'API Cachet qui a la capacité `components.manage` |
| `~/.config/dyingstar/cachet-metrics-token` | Jeton d'API Cachet qui peut ajouter des points de métrique (macro secrète `{$CACHET_API_TOKEN}`) |

```bash
python3 -I zabbix/apply-status.py
```

Le script crée ce qui manque et met à jour le reste :
- les composants Cachet (`CACHET_COMPONENTS` : nom, groupe, ordre, ancien nom à renommer) ;
- l'import des templates (`TEMPLATE_FILES`) ;
- les hôtes (`HOSTS`), avec leurs macros et, si `only_items` est défini, la liste des items actifs. Les ids Cachet des macros `{$CACHET_*}` sont résolus par nom. Les macros secrètes sont lues dans un Secret Kubernetes avec `kubectl` (`secret_macros`, comme `{$NPC_CLIENT_TOKEN}`, contexte indiqué dans `HOSTS`) ou dans un fichier de jeton (`file_secret_macros`, comme `{$CACHET_API_TOKEN}`), et réécrites à chaque exécution : relancer le script après la rotation d'un de ces secrets. Les macros d'hôte que le script ne gère pas ne sont pas touchées ;
- l'utilisateur `cachet-bot` et son jeton (régénéré à chaque exécution) ;
- le media type ;
- l'action.

Les deux jetons du webhook (Cachet et `cachet-bot`) ne vivent que dans les paramètres du media type, côté Zabbix. Ils ne sont jamais dans le dépôt.

> ⚠ Réimporter les templates réactive les triggers désactivés sur un hôte. Il faut les redésactiver après coup si besoin.

### Services de jeu (preprod)

Deux hôtes Zabbix, dans le groupe `DyingStar` :

| Hôte | Surveillé par | Templates | Vue |
| --- | --- | --- | --- |
| `game-preprod` | le serveur Zabbix | « DyingStar game public endpoints » | de l'extérieur, comme un joueur : routes publiques, DNS, Traefik, certificats |
| `game-preprod-internal` | le proxy in-cluster `dyingstar-preprod-proxy` | « DyingStar Horizon », « DyingStar game services internal » | de l'intérieur : chaque service et ses bases, par `*.dyingstar-preprod.svc` |

Tous les composants sont dans le groupe Cachet « Testing (preprod) servers » (Cachet 3 n'a pas de sous-groupes) :

| Composant Cachet | Checks | Sévérité |
| --- | --- | --- |
| Serveur de jeu (id 3) | WebSocket public d'Horizon (101 attendu) ; au moins `{$MIN_GODOT_SERVERS}` serveur Godot actif (métriques de service-monitoring) ; `/api/health` de resourcesdynamic et sa Postgres ; ports de service-persistence (9100, 3001) et ScyllaDB (9042) | High |
| Services de jeu (id 6) | `/api/health` ou `/healthz` d'economie, inventory, market, mission, social, universesimulator, npc, weather, de l'intérieur ; `/api/status` du client PNJ du cluster (`service-npc-cluster-client`, jeton `{$NPC_CLIENT_TOKEN}`) : gateway joignable et au moins un PNJ joué ; les mêmes API par `services-preprod.dyingstar-game.space` ; port des primaires CNPG et du Valkey de social | Average par service, High si aucune API publique ne répond |
| Chat vocal (id 7) | route publique de LiveKit ; LiveKit et son Redis, de l'intérieur | High |
| Chat texte (id 8) | route publique de Mosquitto en `https` (101 en HTTP/1.1, ou 200 : l'agent HTTP de Zabbix négocie HTTP/2, où la poignée de main WebSocket n'existe pas, et le broker sert alors un `index.html`) ; port MQTT 1883 ; `/health` de chatauth | High |
| Administration (id 9) | `/health` de dyingstar-admin, public et interne | High |

Ne vont pas sur Cachet :
- « Horizon: no players connected for 10 minutes » : c'est l'état normal d'une preprod vide ;
- « Horizon: metrics endpoint not reachable » : c'est une panne de la supervision, pas du jeu.

Non supervisé : l'UDP 30101 (WebTransport d'Horizon). Zabbix ne sait pas le tester simplement.

### Services de jeu (prod)

Les services arrivent en prod un par un. Deux hôtes, comme en preprod :

| Hôte | Surveillé par | Template | Composant Cachet |
| --- | --- | --- | --- |
| `game-prod` | le serveur Zabbix | « DyingStar game public endpoints » | « Serveur de jeu », « Services de jeu », « Chat vocal », « Chat texte » et « Administration », groupe « Production servers » |
| `game-prod-internal` | le proxy in-cluster `dyingstar-prod-proxy` | « DyingStar Horizon », « DyingStar game services internal » | « Serveur de jeu », « Services de jeu », « Chat vocal », « Chat texte » et « Administration », groupe « Production servers » |

Les templates couvrent tous les services. Sur ces deux hôtes, `apply-status.py` n'active que les items listés dans `only_items` et désactive les autres. Sans ce filtre, un service pas encore déployé mettrait la page de statut en « Major outage ».

| Service en prod | Items actifs | Composant Cachet |
| --- | --- | --- |
| service-resourcesdynamic | `/api/health` et port 5432 de sa base CNPG (`{$RESOURCESDYNAMIC_DB_HOST}` = `resourcesdynamic-db-rw`) | Serveur de jeu |
| service-persistence | ports 9100 (WebSocket) et 3001 (REST), port 9042 de sa ScyllaDB | Serveur de jeu |
| service-monitoring | `horizon.metrics.raw` du template « DyingStar Horizon » (`{$HORIZON_METRICS_URL}`) : « metrics endpoint not reachable » ne va pas sur Cachet | aucun : une panne du pont de métriques n'empêche pas de jouer |
| horizon | `horizon.godot_servers_active` (au moins `{$MIN_GODOT_SERVERS}` serveur Godot actif, High), `horizon.players_connected` (aussi poussé sur la métrique Cachet « Production », `horizon.players_connected.cachet`), `horizon.players_connect_rate`, `horizon.auth_success_rate` (`game-prod-internal`, métriques de service-monitoring) ; `game.public.ws`, poignée de main WebSocket sur `http://server.dyingstar-game.space/` (`game-prod`, 101 attendu, High). Cette route est derrière `monitoring-allowlist` : les joueurs passent par WebTransport (30001/udp sur dyingstarnode4), qui n'est pas testé. « no players connected for 10 minutes » ne va pas sur Cachet | Serveur de jeu |
| livekit | `game.health[livekit]` et port 6379 de son Redis (`game-prod-internal`) ; `voice.public`, route publique `https://vocal.dyingstar-game.space/` (`game-prod`). Le média (7882/udp sur dyingstarnode4) n'est pas testé | Chat vocal |
| service-social | `game.health[social]`, port 5432 de `social-db` et port 6379 de son Valkey (`game-prod-internal`) ; `services.public[social]`, `https://services.dyingstar-game.space/social/api/health` (`game-prod`). Chaque panne : Average (Partial outage). Le trigger « no public game API answers » (High) attend les autres services | Services de jeu |
| service-economie | `game.health[economie]` et port 5432 de `economie-db` (`game-prod-internal`) ; `services.public[economie]`, `https://services.dyingstar-game.space/economie/api/health` (`game-prod`). Chaque panne : Average (Partial outage) | Services de jeu |
| service-inventory | `game.health[inventory]` et port 5432 de `inventory-db` (`game-prod-internal`) ; `services.public[inventory]`, `https://services.dyingstar-game.space/inventory/api/health` (`game-prod`). Chaque panne : Average (Partial outage) | Services de jeu |
| service-market | `game.health[market]` et port 5432 de `market-db` (`game-prod-internal`) ; `services.public[market]`, `https://services.dyingstar-game.space/market/api/health` (`game-prod`). Chaque panne : Average (Partial outage) | Services de jeu |
| service-mission | `game.health[mission]` et port 5432 de `mission-db` (`game-prod-internal`) ; `services.public[mission]`, `https://services.dyingstar-game.space/mission/api/health` (`game-prod`). Chaque panne : Average (Partial outage) | Services de jeu |
| service-universesimulator | `game.health[universesimulator]` (`/healthz`, port 9600) et port 5432 de `universesimulator-db` (`game-prod-internal`) ; `services.public[universesimulator]`, `https://services.dyingstar-game.space/universesimulator/healthz` (`game-prod`). Chaque panne : Average (Partial outage). Le service reste inerte tant que le monde n'est pas importé : `/healthz` ne le voit pas | Services de jeu |
| service-weather | `game.health[weather]` (`/health`, port 9400) et port 5432 de `weather-db` (`game-prod-internal`). Pas de sonde publique : le service n'a pas de route, Horizon le lit sur `ws://service-weather:9400/ws`. Chaque panne : Average (Partial outage). La base ne garde que les points de reprise du modèle d'atmosphère : la perdre relance le modèle à froid | Services de jeu |
| dyingstar-admin | `game.health[admin]` (`/health`, port 3000, `game-prod-internal`) ; `admin.public`, `https://admin.dyingstar-game.space/health` (`game-prod`). La route publique est derrière `admin-allowlist`, sauf `/health`, ouvert à `monitoring-allowlist` : l'IP du serveur Zabbix doit y rester. Chaque panne : High (Major outage) | Administration |
| textchat | port 1883 de Mosquitto et `game.health[chatauth]` (`game-prod-internal`) ; `chat.public.ws`, route publique `https://chat.dyingstar-game.space/` (`game-prod`). Chaque panne : High (Major outage) : sans broker ni chatauth, plus de chat | Chat texte |

**Quand un service arrive en prod** :
1. Ajouter les clés de ses items à `only_items`.
2. Ajouter son composant Cachet (groupe « Production servers ») à `CACHET_COMPONENTS` et sa macro `{$CACHET_*}` à `cachet_macros`, s'ils n'y sont pas. Sans la macro, ses pannes n'arrivent pas sur Cachet.
3. Relancer `apply-status.py` une fois le service sain.

**Proxy de prod.** Il se connecte au serveur Zabbix (94.76.229.155) sur 10051/tcp. Le pare-feu du serveur Zabbix doit donc accepter l'IP publique de chaque node de prod. Sa clé est dans le Secret `zabbix-psk` du namespace `zabbix`, créé à la main (voir `values-prod.yaml`).

### Brancher un autre composant (Website, Wiki, Horizon…)

1. Mettre le tag `cachet_component=<id>` sur l'hôte Zabbix qui surveille ce composant, avec des triggers dont la sévérité reflète l'impact (Average = panne partielle, High = panne totale).
2. C'est tout : l'action filtre sur le nom du tag, et le webhook lit l'id dans sa valeur. Il faut seulement que le groupe de l'hôte soit lisible par `cachet-bot`. Aujourd'hui il ne lit que le groupe `DyingStar` (`ensure_bot` dans le script).
