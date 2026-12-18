#!/usr/bin/env python3
"""Configure Zabbix + Cachet for the DyingStar status page.

Idempotent: every object is looked up by name, then created or updated. Run it
again after editing a template, cachet-webhook.js or the lists below.

    python3 -I zabbix/apply-status.py

Tokens are read from files outside the repo, never from the command line:
    ~/.config/dyingstar/zabbix-token   Zabbix API token (Super admin user)
    ~/.config/dyingstar/cachet-token   Cachet API token, ability components.manage
    ~/.config/dyingstar/cachet-metrics-token
                                       Cachet API token that may add metric points
                                       (secret host macro {$CACHET_API_TOKEN})

What it sets up (see zabbix/README.md):
  1. Cachet: the components of CACHET_COMPONENTS (created if missing, renamed
     from `rename_from` if needed, ordered inside their group).
  2. Zabbix: the templates of TEMPLATE_FILES (configuration.import).
  3. Zabbix: the hosts of HOSTS, with their templates, tags and macros. The
     {$CACHET_*} macros get the Cachet component ids resolved in step 1. The
     secret macros are read from a Kubernetes Secret with kubectl
     (`secret_macros`) or from a token file (`file_secret_macros`), never
     written anywhere else. Host macros that the script does not manage are
     left alone. The hand-made items of LEGACY_ITEMS are deleted.
  4. Zabbix: the read-only "cachet-bot" user (read on the DyingStar host group)
     and its API token, used by the webhook to read the open problems.
  5. Zabbix: the "Cachet" webhook media type.
  6. Zabbix: the "Cachet status page" action (trigger events tagged
     cachet_component: problem, recovery, update).
"""
import base64
import json
import os
import secrets
import subprocess
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ZABBIX_URL = "https://monitoring.dyingstar-game.com/api_jsonrpc.php"
CACHET_URL = "https://status.dyingstar-game.com"
TOKEN_DIR = os.path.expanduser("~/.config/dyingstar")

HOST_GROUP = "DyingStar"
MEDIA_TYPE = "Cachet"
BOT_USER = "cachet-bot"
BOT_GROUP = "Cachet bot"
ACTION = "Cachet status page"

PROD = "Production servers"
PREPROD = "Testing (preprod) servers"

# Cachet components, by key. `order` is the position inside the group.
CACHET_COMPONENTS = {
    "prod.game": {"group": PROD, "name": "Serveur de jeu", "order": 1,
                  "description": "Horizon et les serveurs Godot : connexion au jeu, chargement et sauvegarde."},
    "prod.auth": {"group": PROD, "name": "Authentification", "order": 2},
    "prod.services": {"group": PROD, "name": "Services de jeu", "order": 3,
                      "description": "Économie, inventaire, marché, missions, social, PNJ, météo, univers."},
    "prod.voice": {"group": PROD, "name": "Chat vocal", "order": 4},
    "prod.chat": {"group": PROD, "name": "Chat texte", "order": 5},
    "prod.admin": {"group": PROD, "name": "Administration", "order": 6,
                   "description": "Console d'administration de l'équipe."},
    "preprod.game": {"group": PREPROD, "name": "Serveur de jeu", "order": 1,
                     "rename_from": "Horizon server",
                     "description": "Horizon et les serveurs Godot : connexion au jeu, chargement et sauvegarde."},
    "preprod.auth": {"group": PREPROD, "name": "Authentification", "order": 2},
    "preprod.services": {"group": PREPROD, "name": "Services de jeu", "order": 3,
                         "description": "Économie, inventaire, marché, missions, social, PNJ, météo, univers."},
    "preprod.voice": {"group": PREPROD, "name": "Chat vocal", "order": 4},
    "preprod.chat": {"group": PREPROD, "name": "Chat texte", "order": 5},
    "preprod.admin": {"group": PREPROD, "name": "Administration", "order": 6,
                      "description": "Console d'administration de l'équipe."},
}

# Imported in this order (the Horizon template is still in the 7.0 XML format).
TEMPLATE_FILES = [
    ("keycloak-zabbix-template.yaml", "yaml"),
    ("horizon-zabbix-template.xml", "xml"),
    ("game-services-zabbix-template.yaml", "yaml"),
]

# Zabbix hosts.
#   proxy           monitored by this proxy (in-cluster), else by the server itself
#   aliases         former host names: the host is found and renamed
#   host_component  Cachet component put in the host tag cachet_component
#                   (Keycloak: all triggers of the host feed one component)
#   cachet_macros   {$CACHET_*} macro -> Cachet component (per-trigger tags)
#   secret_macros   macro -> (kube-context, namespace, Secret, key): set as a
#                   Zabbix secret macro from the cluster (kubectl)
#   file_secret_macros
#                   macro -> token file in ~/.config/dyingstar: set as a
#                   Zabbix secret macro
#   only_items      item keys to enable; every other item of the host is
#                   disabled. For an environment where only some of the services
#                   of a template are deployed. Absent: item statuses are left
#                   alone.
HOSTS = [
    {
        "host": "keycloak-prod",
        "env": "prod",
        "templates": ["DyingStar Keycloak", "DyingStar Keycloak Traefik nodes"],
        "macros": {"{$KC_URL}": "https://auth.dyingstar-game.com"},
        "host_component": "prod.auth",
        "description": "Keycloak checked from outside the cluster; see zabbix/README.md.",
    },
    {
        "host": "keycloak-preprod",
        "env": "preprod",
        "templates": ["DyingStar Keycloak"],
        "macros": {"{$KC_URL}": "https://auth-preprod.dyingstar-game.com"},
        "host_component": "preprod.auth",
        "description": "Keycloak checked from outside the cluster; see zabbix/README.md.",
    },
    {
        "host": "game-preprod",
        "env": "preprod",
        "templates": ["DyingStar game public endpoints"],
        "macros": {
            "{$GAME_WS_URL}": "http://server-preprod.dyingstar-game.space/",
            "{$CHAT_WS_URL}": "https://chat-preprod.dyingstar-game.space/",
            "{$VOICE_URL}": "http://vocal-preprod.dyingstar-game.space/",
            "{$ADMIN_URL}": "https://admin-preprod.dyingstar-game.space",
            "{$SERVICES_URL}": "https://services-preprod.dyingstar-game.space",
        },
        "cachet_macros": {
            "{$CACHET_GAME}": "preprod.game",
            "{$CACHET_SERVICES}": "preprod.services",
            "{$CACHET_VOICE}": "preprod.voice",
            "{$CACHET_CHAT}": "preprod.chat",
            "{$CACHET_ADMIN}": "preprod.admin",
        },
        "description": "Preprod game entry points checked from outside the cluster; see zabbix/README.md.",
    },
    {
        "host": "game-preprod-internal",
        "aliases": ["dyingstar-preprod-monitoring"],
        "env": "preprod",
        "proxy": "dyingstar-preprod-proxy",
        "templates": ["DyingStar Horizon", "DyingStar game services internal"],
        "macros": {
            "{$HORIZON_METRICS_URL}": "http://service-monitoring.dyingstar-preprod.svc:9300/metrics",
            "{$K8S_NS}": "dyingstar-preprod",
            # Cachet metric "Testing (preprod)": players connected (status page chart).
            "{$CACHET_METRIC_PLAYERS_ID}": "2",
        },
        "secret_macros": {
            # The cluster NPC client's API token (its /api/status).
            "{$NPC_CLIENT_TOKEN}": ("dyingstar", "dyingstar-preprod", "service-npc-cluster-client-api", "token"),
        },
        "file_secret_macros": {"{$CACHET_API_TOKEN}": "cachet-metrics-token"},
        "cachet_macros": {
            "{$CACHET_GAME}": "preprod.game",
            "{$CACHET_SERVICES}": "preprod.services",
            "{$CACHET_VOICE}": "preprod.voice",
            "{$CACHET_CHAT}": "preprod.chat",
            "{$CACHET_ADMIN}": "preprod.admin",
        },
        "description": "Preprod game services checked from inside the cluster (in-cluster proxy); see zabbix/README.md.",
    },
    {
        "host": "game-prod",
        "env": "prod",
        "templates": ["DyingStar game public endpoints"],
        "macros": {
            # Horizon's WebSocket route, behind monitoring-allowlist (players use WebTransport).
            "{$GAME_WS_URL}": "http://server.dyingstar-game.space/",
            "{$VOICE_URL}": "https://vocal.dyingstar-game.space/",
            "{$SERVICES_URL}": "https://services.dyingstar-game.space",
            "{$CHAT_WS_URL}": "https://chat.dyingstar-game.space/",
            "{$ADMIN_URL}": "https://admin.dyingstar-game.space",
        },
        "cachet_macros": {
            "{$CACHET_GAME}": "prod.game",
            "{$CACHET_SERVICES}": "prod.services",
            "{$CACHET_VOICE}": "prod.voice",
            "{$CACHET_CHAT}": "prod.chat",
            "{$CACHET_ADMIN}": "prod.admin",
        },
        # Same rule as game-prod-internal: the public routes of each service
        # when it goes to prod.
        "only_items": [
            # Horizon (« Serveur de jeu ») : WebSocket handshake on its route.
            "game.public.ws",
            "voice.public",
            "services.public[social]",
            "chat.public.ws",
            "services.public[economie]",
            "services.public[inventory]",
            "services.public[mission]",
            "services.public[market]",
            "services.public[universesimulator]",
            # dyingstar-admin (« Administration ») : /health, behind monitoring-allowlist.
            "admin.public",
        ],
        "description": "Prod game entry points checked from outside the cluster; see zabbix/README.md.",
    },
    {
        "host": "game-prod-internal",
        "env": "prod",
        "proxy": "dyingstar-prod-proxy",
        "templates": ["DyingStar Horizon", "DyingStar game services internal"],
        "macros": {
            "{$HORIZON_METRICS_URL}": "http://service-monitoring.dyingstar-prod.svc:9300/metrics",
            "{$K8S_NS}": "dyingstar-prod",
            "{$RESOURCESDYNAMIC_DB_HOST}": "resourcesdynamic-db-rw",
            # Cachet metric "Production": players connected (status page chart).
            "{$CACHET_METRIC_PLAYERS_ID}": "1",
        },
        "file_secret_macros": {"{$CACHET_API_TOKEN}": "cachet-metrics-token"},
        "cachet_macros": {
            "{$CACHET_GAME}": "prod.game",
            "{$CACHET_SERVICES}": "prod.services",
            "{$CACHET_VOICE}": "prod.voice",
            "{$CACHET_CHAT}": "prod.chat",
            "{$CACHET_ADMIN}": "prod.admin",
        },
        # Add the items of each service when it goes to prod.
        "only_items": [
            "game.health[resourcesdynamic]",
            "net.tcp.service[tcp,{$RESOURCESDYNAMIC_DB_HOST}.{$K8S_NS}.svc,5432]",
            "net.tcp.service[tcp,service-persistence.{$K8S_NS}.svc,9100]",
            "net.tcp.service[tcp,service-persistence.{$K8S_NS}.svc,3001]",
            "net.tcp.service[tcp,service-persistence-scylladb.{$K8S_NS}.svc,9042]",
            # service-monitoring: the raw scrape (trigger "metrics endpoint not
            # reachable", not on Cachet), and Horizon's metrics derived from it.
            "horizon.metrics.raw",
            # Horizon (« Serveur de jeu »): at least {$MIN_GODOT_SERVERS} Godot
            # servers; players (no Cachet trigger), connects, auth success.
            "horizon.godot_servers_active",
            "horizon.players_connected",
            "horizon.players_connect_rate",
            "horizon.auth_success_rate",
            # The players connected, pushed to the Cachet metric "Production".
            "horizon.players_connected.cachet",
            "game.health[livekit]",
            "net.tcp.service[tcp,livekit-redis.{$K8S_NS}.svc,6379]",
            "game.health[social]",
            "net.tcp.service[tcp,social-db-rw.{$K8S_NS}.svc,5432]",
            "net.tcp.service[tcp,service-social-valkey.{$K8S_NS}.svc,6379]",
            # textchat: the broker's MQTT port and chatauth (both « Chat texte »).
            "net.tcp.service[tcp,textchat-mosquitto.{$K8S_NS}.svc,1883]",
            "game.health[chatauth]",
            # service-economie (« Services de jeu »).
            "game.health[economie]",
            "net.tcp.service[tcp,economie-db-rw.{$K8S_NS}.svc,5432]",
            # service-inventory and service-mission (« Services de jeu »).
            "game.health[inventory]",
            "net.tcp.service[tcp,inventory-db-rw.{$K8S_NS}.svc,5432]",
            "game.health[mission]",
            "net.tcp.service[tcp,mission-db-rw.{$K8S_NS}.svc,5432]",
            # service-market (« Services de jeu »).
            "game.health[market]",
            "net.tcp.service[tcp,market-db-rw.{$K8S_NS}.svc,5432]",
            # service-universesimulator (« Services de jeu »).
            "game.health[universesimulator]",
            "net.tcp.service[tcp,universesimulator-db-rw.{$K8S_NS}.svc,5432]",
            # service-weather (« Services de jeu »).
            "game.health[weather]",
            "net.tcp.service[tcp,weather-db-rw.{$K8S_NS}.svc,5432]",
            # dyingstar-admin (« Administration »).
            "game.health[admin]",
        ],
        "description": "Prod game services checked from inside the cluster (in-cluster proxy); see zabbix/README.md.",
    },
]

# Items once made by hand on the hosts, now in a template: deleted from every
# host of HOSTS (only the host's own copy, never a template item).
#   cachet.push.players.connected.push  game-preprod-internal, replaced by
#                                       horizon.players_connected.cachet
LEGACY_ITEMS = ["cachet.push.players.connected.push"]

EVENT_SOURCE_TRIGGERS = 0
BOT_TOKEN = "cachet-webhook"


def read_token(name):
    path = os.path.join(TOKEN_DIR, name)
    with open(path) as f:
        token = f.read().strip()
    if not token:
        sys.exit(f"{path} is empty")
    return token


def http(method, url, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Content-Type": "application/json", "Accept": "application/json",
        "User-Agent": "dyingstar-status-sync", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} {url}: HTTP {e.code} {e.read()[:500]!r}")


class Zabbix:
    def __init__(self, token):
        self.headers = {"Authorization": f"Bearer {token}"}
        self.id = 0

    def __call__(self, method, params):
        self.id += 1
        out = http("POST", ZABBIX_URL, {"jsonrpc": "2.0", "method": method,
                                        "params": params, "id": self.id}, self.headers)
        if "error" in out:
            sys.exit(f"Zabbix {method}: {out['error']}")
        return out["result"]


def cachet_components(token):
    """{group name: (group id, {component name: id})} from the Cachet API."""
    headers = {"Authorization": f"Bearer {token}"}
    groups = http("GET", f"{CACHET_URL}/api/component-groups?include=components&per_page=100",
                  headers=headers)
    names = {}
    for g in groups["data"]:
        comps = {}
        for ref in g.get("relationships", {}).get("components", {}).get("data", []):
            c = http("GET", f"{CACHET_URL}/api/components/{ref['id']}", headers=headers)
            comps[c["data"]["attributes"]["name"]] = int(ref["id"])
        names[g["attributes"]["name"]] = (int(g["id"]), comps)
    return names


def ensure_cachet_components(token):
    """Create, rename and order the components; return {key: component id}."""
    headers = {"Authorization": f"Bearer {token}"}
    groups = cachet_components(token)
    ids = {}
    for key, comp in CACHET_COMPONENTS.items():
        if comp["group"] not in groups:
            sys.exit(f"Cachet group {comp['group']!r} not found")
        group_id, existing = groups[comp["group"]]
        fields = {"order": comp["order"]}
        if "description" in comp:
            fields["description"] = comp["description"]
        if comp["name"] in existing:
            cid = existing[comp["name"]]
        elif comp.get("rename_from") in existing:
            cid = existing.pop(comp["rename_from"])
            fields["name"] = comp["name"]
            print(f"  cachet: renamed {comp['rename_from']!r} -> {comp['name']!r} (id {cid})")
        else:
            created = http("POST", f"{CACHET_URL}/api/components",
                           {"name": comp["name"], "status": 1, "component_group_id": group_id},
                           headers)
            cid = int(created["data"]["id"])
            print(f"  cachet: created {comp['name']!r} in {comp['group']!r} (id {cid})")
        existing[comp["name"]] = cid
        http("PUT", f"{CACHET_URL}/api/components/{cid}", fields, headers)
        ids[key] = cid
    return ids


def ensure_templates(z):
    rules = {
        "template_groups": {"createMissing": True, "updateExisting": True},
        "templates": {"createMissing": True, "updateExisting": True},
        "items": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
        "triggers": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
        "graphs": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
        "templateLinkage": {"createMissing": True},
    }
    for name, fmt in TEMPLATE_FILES:
        with open(os.path.join(HERE, name)) as f:
            z("configuration.import", {"format": fmt, "source": f.read(), "rules": rules})
    wanted = sorted({t for h in HOSTS for t in h["templates"]})
    found = z("template.get", {"output": ["templateid", "host"], "filter": {"host": wanted}})
    templateids = {t["host"]: t["templateid"] for t in found}
    missing = set(wanted) - set(templateids)
    if missing:
        sys.exit(f"templates not found after import: {sorted(missing)}")
    return templateids


def ensure_hostgroup(z):
    found = z("hostgroup.get", {"output": ["groupid"], "filter": {"name": [HOST_GROUP]}})
    if found:
        return found[0]["groupid"]
    return z("hostgroup.create", {"name": HOST_GROUP})["groupids"][0]


def ensure_host(z, spec, groupid, templateids, components):
    tags = [{"tag": "env", "value": spec["env"]}]
    if "host_component" in spec:
        tags.insert(0, {"tag": "cachet_component", "value": str(components[spec["host_component"]])})
    params = {
        "host": spec["host"],
        "name": spec["host"],
        "groups": [{"groupid": groupid}],
        "templates": [{"templateid": templateids[t]} for t in spec["templates"]],
        "tags": tags,
        "description": spec["description"],
    }
    if "proxy" in spec:
        proxies = z("proxy.get", {"output": ["proxyid"], "filter": {"name": [spec["proxy"]]}})
        if not proxies:
            sys.exit(f"Zabbix proxy {spec['proxy']!r} not found")
        params.update({"monitored_by": 1, "proxyid": proxies[0]["proxyid"]})
    else:
        params["monitored_by"] = 0
    names = [spec["host"]] + spec.get("aliases", [])
    found = z("host.get", {"output": ["hostid", "host"], "filter": {"host": names}})
    if len(found) > 1:
        sys.exit(f"several Zabbix hosts match {names}: {[h['host'] for h in found]}")
    if found:
        hostid = found[0]["hostid"]
        if found[0]["host"] != spec["host"]:
            print(f"  zabbix: renamed host {found[0]['host']!r} -> {spec['host']!r}")
        # host.update does not touch the macros (they are not in params).
        z("host.update", {"hostid": hostid, **params})
    else:
        hostid = z("host.create", params)["hostids"][0]
    macros = dict(spec.get("macros", {}))
    for macro, key in spec.get("cachet_macros", {}).items():
        macros[macro] = str(components[key])
    ensure_macros(z, hostid, macros)
    secret_values = {macro: kube_secret(*ref) for macro, ref in spec.get("secret_macros", {}).items()}
    secret_values.update({macro: read_token(name) for macro, name in spec.get("file_secret_macros", {}).items()})
    ensure_secret_macros(z, hostid, secret_values)
    delete_legacy_items(z, spec["host"], hostid)
    if "only_items" in spec:
        ensure_only_items(z, spec["host"], hostid, spec["only_items"])
    return hostid


def delete_legacy_items(z, host, hostid):
    """Delete the host's own (hand-made) items whose key is in LEGACY_ITEMS."""
    items = z("item.get", {"output": ["itemid", "key_", "templateid"], "hostids": [hostid],
                           "filter": {"key_": LEGACY_ITEMS}})
    own = [i for i in items if i["templateid"] == "0"]
    if own:
        z("item.delete", [i["itemid"] for i in own])
        print(f"  zabbix: {host}: deleted legacy item(s) {sorted(i['key_'] for i in own)}")


def ensure_only_items(z, host, hostid, keys):
    """Enable the listed items of the host and disable all the others."""
    items = z("item.get", {"output": ["itemid", "key_", "status"], "hostids": [hostid]})
    unknown = set(keys) - {i["key_"] for i in items}
    if unknown:
        sys.exit(f"{host}: only_items not found on the host: {sorted(unknown)}")
    for item in items:
        status = "0" if item["key_"] in keys else "1"  # 0 = enabled
        if item["status"] != status:
            z("item.update", {"itemid": item["itemid"], "status": int(status)})
    print(f"  zabbix: {host}: {len(keys)} of {len(items)} items enabled")


def ensure_macros(z, hostid, macros):
    """Create or update only the given host macros; leave the others alone."""
    existing = {m["macro"]: m for m in z("usermacro.get", {
        "output": ["hostmacroid", "macro", "value", "type"], "hostids": [hostid]})}
    for macro, value in macros.items():
        current = existing.get(macro)
        if current is None:
            z("usermacro.create", {"hostid": hostid, "macro": macro, "value": value})
        elif current["value"] != value or current["type"] != "0":
            z("usermacro.update", {"hostmacroid": current["hostmacroid"], "value": value, "type": 0})


def kube_secret(context, namespace, name, key):
    """One key of a Kubernetes Secret, or None (with a warning) if it is missing."""
    try:
        out = subprocess.run(
            ["kubectl", "--context", context, "-n", namespace, "get", "secret", name,
             "-o", f"jsonpath={{.data.{key}}}"],
            capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"  warning: secret {namespace}/{name} unreadable ({getattr(e, 'stderr', e)!s})".rstrip())
        return None
    if not out:
        print(f"  warning: secret {namespace}/{name} has no key {key!r}")
        return None
    return base64.b64decode(out).decode()


def ensure_secret_macros(z, hostid, values):
    """Secret host macros (type 1), macro -> value (None: unreadable, left as is).
    Zabbix never returns their value, so they are rewritten on every run (a
    rotated Secret or token file is picked up). A plain macro of the same name
    becomes secret."""
    if not values:
        return
    existing = {m["macro"]: m for m in z("usermacro.get", {
        "output": ["hostmacroid", "macro"], "hostids": [hostid]})}
    for macro, value in values.items():
        if value is None:
            print(f"  zabbix: {macro} left as is")
            continue
        current = existing.get(macro)
        if current is None:
            z("usermacro.create", {"hostid": hostid, "macro": macro, "value": value, "type": 1})
        else:
            z("usermacro.update", {"hostmacroid": current["hostmacroid"], "value": value, "type": 1})


def ensure_mediatype(z, cachet_token, bot_token):
    with open(os.path.join(HERE, "cachet-webhook.js")) as f:
        script = f.read()
    message = {"subject": "{EVENT.NAME}",
               "message": "{HOST.NAME}: {EVENT.NAME} is {EVENT.STATUS} ({EVENT.SEVERITY})."}
    params = {
        "name": MEDIA_TYPE,
        "type": 4,  # webhook
        "script": script,
        "timeout": "15s",
        "process_tags": 0,
        "status": 0,
        "description": "Updates a Cachet 3 component (status.dyingstar-game.com). See zabbix/README.md.",
        "parameters": [
            {"name": "cachet_url", "value": CACHET_URL},
            {"name": "cachet_token", "value": cachet_token},
            {"name": "zabbix_url", "value": ZABBIX_URL},
            {"name": "zabbix_token", "value": bot_token},
            {"name": "component_id", "value": "{EVENT.TAGS.cachet_component}"},
        ],
        "message_templates": [
            {"eventsource": EVENT_SOURCE_TRIGGERS, "recovery": r, **message} for r in (0, 1, 2)
        ],
    }
    found = z("mediatype.get", {"output": ["mediatypeid"], "filter": {"name": [MEDIA_TYPE]}})
    if found:
        params["mediatypeid"] = found[0]["mediatypeid"]
        z("mediatype.update", params)
        return found[0]["mediatypeid"]
    return z("mediatype.create", params)["mediatypeids"][0]


def ensure_bot(z, groupid):
    """Read-only user: receives the Cachet messages and owns the webhook token."""
    rights = [{"id": groupid, "permission": 2}]  # read
    groups = z("usergroup.get", {"output": ["usrgrpid"], "filter": {"name": [BOT_GROUP]}})
    if groups:
        usrgrpid = groups[0]["usrgrpid"]
        z("usergroup.update", {"usrgrpid": usrgrpid, "gui_access": 3, "hostgroup_rights": rights})
    else:
        usrgrpid = z("usergroup.create", {"name": BOT_GROUP, "gui_access": 3,
                                          "hostgroup_rights": rights})["usrgrpids"][0]
    role = z("role.get", {"output": ["roleid"], "filter": {"name": ["User role"]}})[0]["roleid"]
    found = z("user.get", {"output": ["userid"], "filter": {"username": [BOT_USER]}})
    if found:
        z("user.update", {"userid": found[0]["userid"], "usrgrps": [{"usrgrpid": usrgrpid}],
                          "roleid": role})
        return found[0]["userid"]
    return z("user.create", {"username": BOT_USER, "name": "Cachet", "surname": "bot",
                             "passwd": secrets.token_urlsafe(32) + "aA1!",
                             "usrgrps": [{"usrgrpid": usrgrpid}], "roleid": role})["userids"][0]


def bot_token(z, userid):
    """(Re)generate the bot's API token; it only lives in the media type."""
    found = z("token.get", {"output": ["tokenid"], "userids": [userid],
                            "filter": {"name": [BOT_TOKEN]}})
    if found:
        tokenid = found[0]["tokenid"]
    else:
        tokenid = z("token.create", {"name": BOT_TOKEN, "userid": userid,
                                     "description": "Read open problems from the Cachet webhook."})["tokenids"][0]
    return z("token.generate", [tokenid])[0]["token"]


def set_bot_media(z, userid, mediatypeid):
    z("user.update", {"userid": userid, "medias": [{
        "mediatypeid": mediatypeid, "sendto": "cachet", "active": 0,
        "severity": 63, "period": "1-7,00:00-24:00"}]})


def ensure_action(z, mediatypeid, userid):
    op = {"operationtype": 0,
          "opmessage": {"default_msg": 1, "mediatypeid": mediatypeid},
          "opmessage_usr": [{"userid": userid}]}
    params = {
        "name": ACTION,
        "eventsource": EVENT_SOURCE_TRIGGERS,
        "status": 0,
        "esc_period": "1h",
        # Event tag name equals cachet_component (inherited from the host tag).
        "filter": {"evaltype": 0, "conditions": [
            {"conditiontype": 25, "operator": 0, "value": "cachet_component"}]},
        "operations": [op],
        "recovery_operations": [op],
        "update_operations": [op],
    }
    found = z("action.get", {"output": ["actionid", "eventsource"], "filter": {"name": [ACTION]}})
    if found and found[0]["eventsource"] != str(EVENT_SOURCE_TRIGGERS):
        z("action.delete", [found[0]["actionid"]])  # event source cannot be changed
        found = []
    if found:
        params.pop("eventsource")
        params["actionid"] = found[0]["actionid"]
        z("action.update", params)
        return found[0]["actionid"]
    return z("action.create", params)["actionids"][0]


def main():
    z = Zabbix(read_token("zabbix-token"))
    cachet_token = read_token("cachet-token")

    components = ensure_cachet_components(cachet_token)
    for key, cid in components.items():
        print(f"cachet component {key}: {cid}")

    templateids = ensure_templates(z)
    print(f"templates: {templateids}")
    groupid = ensure_hostgroup(z)
    for spec in HOSTS:
        hostid = ensure_host(z, spec, groupid, templateids, components)
        print(f"host {spec['host']}: {hostid}")

    userid = ensure_bot(z, groupid)
    mediatypeid = ensure_mediatype(z, cachet_token, bot_token(z, userid))
    set_bot_media(z, userid, mediatypeid)
    print(f"media type {MEDIA_TYPE}: {mediatypeid}, user {BOT_USER}: {userid}")

    actionid = ensure_action(z, mediatypeid, userid)
    print(f"action {ACTION}: {actionid}")


if __name__ == "__main__":
    main()
