# Zabbix

Le serveur Zabbix est hors des clusters : https://monitoring.dyingstar-game.com (Zabbix 7.4). La page de statut publique est https://status.dyingstar-game.com (Cachet 3).

| Fichier | Rôle |
| --- | --- |
| `Chart.yaml`, `values*.yaml` | Chart parapluie : proxy Zabbix et Agent2 in-cluster (pas déployé par ArgoCD aujourd'hui) |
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

Il faut deux jetons, rangés dans des fichiers locaux hors du dépôt (`chmod 600`) :

| Fichier | Contenu |
| --- | --- |
| `~/.config/dyingstar/zabbix-token` | Jeton d'API Zabbix (Users → API tokens) d'un utilisateur Super admin |
| `~/.config/dyingstar/cachet-token` | Jeton d'API Cachet qui a la capacité `components.manage` |

```bash
python3 -I zabbix/apply-status.py
```

Le script crée ce qui manque et met à jour le reste :
- les composants Cachet (`CACHET_COMPONENTS` : nom, groupe, ordre, ancien nom à renommer) ;
- l'import des templates (`TEMPLATE_FILES`) ;
- les hôtes (`HOSTS`), avec leurs macros. Les ids Cachet des macros `{$CACHET_*}` sont résolus par nom. Les macros secrètes (`secret_macros`, comme `{$NPC_CLIENT_TOKEN}`) sont lues dans un Secret Kubernetes avec `kubectl` (contexte indiqué dans `HOSTS`) et réécrites à chaque exécution : relancer le script après la rotation d'un de ces Secrets. Les macros d'hôte que le script ne gère pas ne sont pas touchées ;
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
| Chat texte (id 8) | WebSocket MQTT public de Mosquitto (101 attendu) ; port MQTT 1883 | High |
| Administration (id 9) | `/health` de dyingstar-admin, public et interne | High |

Ne vont pas sur Cachet :
- « Horizon: no players connected for 10 minutes » : c'est l'état normal d'une preprod vide ;
- « Horizon: metrics endpoint not reachable » : c'est une panne de la supervision, pas du jeu.

Non supervisé : l'UDP 30101 (WebTransport d'Horizon). Zabbix ne sait pas le tester simplement.

Pour la prod, le moment venu :
1. Ajouter dans `HOSTS` deux hôtes `game-prod` et `game-prod-internal`, avec les mêmes templates et les URL et namespace de prod. L'hôte interne demande un proxy dans le cluster de prod.
2. Ajouter dans `CACHET_COMPONENTS` les composants du groupe « Production servers ».

### Brancher un autre composant (Website, Wiki, Horizon…)

1. Mettre le tag `cachet_component=<id>` sur l'hôte Zabbix qui surveille ce composant, avec des triggers dont la sévérité reflète l'impact (Average = panne partielle, High = panne totale).
2. C'est tout : l'action filtre sur le nom du tag, et le webhook lit l'id dans sa valeur. Il faut seulement que le groupe de l'hôte soit lisible par `cachet-bot`. Aujourd'hui il ne lit que le groupe `DyingStar` (`ensure_bot` dans le script).
