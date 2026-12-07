#!/usr/bin/env python3
"""Configure Zabbix + Cachet for the external Keycloak monitoring.

Idempotent: every object is looked up by name, then created or updated. Run it
again after editing keycloak-zabbix-template.yaml or cachet-webhook.js.

    python3 -I zabbix/apply-keycloak-status.py

Tokens are read from files outside the repo, never from the command line:
    ~/.config/dyingstar/zabbix-token   Zabbix API token (Super admin user)
    ~/.config/dyingstar/cachet-token   Cachet API token, ability components.manage

What it sets up (see zabbix/README.md):
  1. Cachet: the "Authentification" component of the "Production servers" group
     (created if missing). Preprod uses the existing component of the
     "Testing (preprod) servers" group.
  2. Zabbix: the two templates of keycloak-zabbix-template.yaml.
  3. Zabbix: the hosts keycloak-prod and keycloak-preprod (monitored by server).
  4. Zabbix: the read-only "cachet-bot" user (read on the DyingStar host group)
     and its API token, used by the webhook to read the open problems.
  5. Zabbix: the "Cachet" webhook media type.
  6. Zabbix: the "Cachet status page" action (trigger events tagged
     cachet_component: problem, recovery, update).
"""
import json
import os
import secrets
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
COMPONENT_NAME = "Authentification"

# Environment -> Zabbix host, Cachet group, templates, host macros.
ENVIRONMENTS = [
    {
        "env": "prod",
        "host": "keycloak-prod",
        "cachet_group": "Production servers",
        "templates": ["DyingStar Keycloak", "DyingStar Keycloak Traefik nodes"],
        "macros": {"{$KC_URL}": "https://auth.dyingstar-game.com"},
    },
    {
        "env": "preprod",
        "host": "keycloak-preprod",
        "cachet_group": "Testing (preprod) servers",
        "templates": ["DyingStar Keycloak"],
        "macros": {"{$KC_URL}": "https://auth-preprod.dyingstar-game.com"},
    },
]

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
    """{group name: {component name: id}} from the public API."""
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


def ensure_cachet_component(token, group_name):
    groups = cachet_components(token)
    if group_name not in groups:
        sys.exit(f"Cachet group {group_name!r} not found")
    group_id, comps = groups[group_name]
    if COMPONENT_NAME in comps:
        return comps[COMPONENT_NAME]
    created = http("POST", f"{CACHET_URL}/api/components",
                   {"name": COMPONENT_NAME, "status": 1, "component_group_id": group_id},
                   {"Authorization": f"Bearer {token}"})
    print(f"  cachet: created {COMPONENT_NAME!r} in {group_name!r} (id {created['data']['id']})")
    return int(created["data"]["id"])


def ensure_templates(z):
    with open(os.path.join(HERE, "keycloak-zabbix-template.yaml")) as f:
        source = f.read()
    rules = {
        "template_groups": {"createMissing": True, "updateExisting": True},
        "templates": {"createMissing": True, "updateExisting": True},
        "items": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
        "triggers": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
        "templateLinkage": {"createMissing": True},
    }
    z("configuration.import", {"format": "yaml", "source": source, "rules": rules})
    found = z("template.get", {"output": ["templateid", "host"],
                               "filter": {"host": ["DyingStar Keycloak",
                                                   "DyingStar Keycloak Traefik nodes"]}})
    return {t["host"]: t["templateid"] for t in found}


def ensure_hostgroup(z):
    found = z("hostgroup.get", {"output": ["groupid"], "filter": {"name": [HOST_GROUP]}})
    if found:
        return found[0]["groupid"]
    return z("hostgroup.create", {"name": HOST_GROUP})["groupids"][0]


def ensure_host(z, env, groupid, templateids, component_id):
    params = {
        "host": env["host"],
        "groups": [{"groupid": groupid}],
        "templates": [{"templateid": templateids[t]} for t in env["templates"]],
        "macros": [{"macro": k, "value": v} for k, v in env["macros"].items()],
        "tags": [{"tag": "cachet_component", "value": str(component_id)},
                 {"tag": "env", "value": env["env"]}],
        "monitored_by": 0,
        "description": "Keycloak checked from outside the cluster; see zabbix/README.md.",
    }
    found = z("host.get", {"output": ["hostid"], "filter": {"host": [env["host"]]}})
    if found:
        params["hostid"] = found[0]["hostid"]
        z("host.update", params)
        return found[0]["hostid"]
    return z("host.create", params)["hostids"][0]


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

    components = {}
    for env in ENVIRONMENTS:
        components[env["env"]] = ensure_cachet_component(cachet_token, env["cachet_group"])
        print(f"cachet component {env['env']}: {components[env['env']]}")

    templateids = ensure_templates(z)
    print(f"templates: {templateids}")
    groupid = ensure_hostgroup(z)
    for env in ENVIRONMENTS:
        hostid = ensure_host(z, env, groupid, templateids, components[env["env"]])
        print(f"host {env['host']}: {hostid}")

    userid = ensure_bot(z, groupid)
    mediatypeid = ensure_mediatype(z, cachet_token, bot_token(z, userid))
    set_bot_media(z, userid, mediatypeid)
    print(f"media type {MEDIA_TYPE}: {mediatypeid}, user {BOT_USER}: {userid}")

    actionid = ensure_action(z, mediatypeid, userid)
    print(f"action {ACTION}: {actionid}")


if __name__ == "__main__":
    main()
