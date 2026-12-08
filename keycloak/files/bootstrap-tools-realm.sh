#!/usr/bin/env bash
#
# bootstrap-tools-realm.sh — the tools realm of the contributors' Keycloak (dev-shared,
# auth.dev.dyingstar-game.space): the accounts the Godot editor's tools sign in with —
# today the Asset TurnTable, which reads and writes the asset reviews through
# service-social (/api/asset-reviews).
#
# Run by the chart's Job templates/job-bootstrap-tools-realm.yaml (`toolsRealm.enabled`),
# after each sync (Helm post-install/-upgrade hook, ArgoCD PostSync), inside the DyingStar
# Keycloak image: it carries kcadm.sh and the Discord provider's own script
# /opt/keycloak/scripts/bootstrap-discord-idp.sh. Idempotent: creates, then updates.
#
#   - realm `dyingstar-tools`, login through Discord only (same SPI as the players'
#     realm of preprod, so a contributor uses the Discord account they already have);
#   - public client `dyingstar-editor`: sign-in by code (OAuth 2.0 device authorization
#     grant), no secret, a consent screen, short access tokens, refresh tokens rotated and
#     bounded by the session (7 days idle, 30 days at most);
#   - realm roles `asset-reviewer` (read the history, write decisions) and `asset-viewer`
#     (read the history), given by hand in the console.
#
# Why a realm of its own, and not the players' one: the editor keeps its refresh token on
# disk (the project's .godot/), and its sign-in can be started by anyone. A token of this
# realm has another issuer: every game service refuses it, service-social takes it on the
# asset reviews only (ASSET_REVIEWS_OIDC_ISSUER).
#
# Environment:
#   KC_SERVER_URL              e.g. http://keycloak:8080/
#   KEYCLOAK_ADMIN             admin username (master realm)
#   KEYCLOAK_ADMIN_PASSWORD    admin password
#   DISCORD_CLIENT_ID          Discord application client id
#   DISCORD_CLIENT_SECRET      Discord application client secret
#   REALM, REALM_DISPLAY_NAME, CLIENT_ID, REVIEWER_ROLE, VIEWER_ROLE (defaults below)
#
set -euo pipefail

: "${KC_SERVER_URL:?KC_SERVER_URL is required}"
: "${KEYCLOAK_ADMIN:?KEYCLOAK_ADMIN is required}"
: "${KEYCLOAK_ADMIN_PASSWORD:?KEYCLOAK_ADMIN_PASSWORD is required}"
: "${DISCORD_CLIENT_ID:?DISCORD_CLIENT_ID is required}"
: "${DISCORD_CLIENT_SECRET:?DISCORD_CLIENT_SECRET is required}"

REALM="${REALM:-dyingstar-tools}"
REALM_DISPLAY_NAME="${REALM_DISPLAY_NAME:-DyingStar Tools}"
CLIENT_ID="${CLIENT_ID:-dyingstar-editor}"
REVIEWER_ROLE="${REVIEWER_ROLE:-asset-reviewer}"
VIEWER_ROLE="${VIEWER_ROLE:-asset-viewer}"

KCADM=/opt/keycloak/bin/kcadm.sh

# Reads a `--fields id,<name field> --format csv --noquotes` listing on stdin and prints
# the id of the row whose name matches $1. Pure bash: the image has neither awk nor jq.
csv_id_by_name() {
  local want="$1" id name rest
  while IFS=, read -r id name rest; do
    if [ "$name" = "$want" ]; then
      printf '%s' "$id"
      return 0
    fi
  done
  return 0
}

# kcadm exits non-zero on an empty result; let the caller test for an empty string.
kc_get() {
  $KCADM "$@" 2>/dev/null || true
}

# Port open != admin API up: retry the login until Keycloak answers.
until $KCADM config credentials --server "${KC_SERVER_URL%/}" --realm master \
      --user "$KEYCLOAK_ADMIN" --password "$KEYCLOAK_ADMIN_PASSWORD" 2>/dev/null; do
  echo "waiting for the keycloak admin API..."
  sleep 5
done

# ── realm ───────────────────────────────────────────────────────────────────
# Tokens: 5 min access tokens; the refresh token the editor keeps lives as long as the
# session, 7 days without use and 30 days at most, and is rotated at each use (a stolen
# one used once makes the next use of either fail). Events: every login, code and token,
# and every change made in the console, kept 90 days (Realm settings > Events).
REALM_ARGS=(
  -s "displayName=$REALM_DISPLAY_NAME"
  -s enabled=true
  -s registrationAllowed=false
  -s resetPasswordAllowed=false
  -s accessTokenLifespan=300
  -s ssoSessionIdleTimeout=604800
  -s ssoSessionMaxLifespan=2592000
  -s revokeRefreshToken=true
  -s refreshTokenMaxReuse=0
  -s oauth2DeviceCodeLifespan=600
  -s oauth2DevicePollingInterval=5
  -s eventsEnabled=true
  -s eventsExpiration=7776000
  -s adminEventsEnabled=true
  -s adminEventsDetailsEnabled=false
)
if $KCADM get "realms/$REALM" >/dev/null 2>&1; then
  echo "realm $REALM: updating"
  $KCADM update "realms/$REALM" "${REALM_ARGS[@]}"
else
  echo "realm $REALM: creating"
  $KCADM create realms -s "realm=$REALM" "${REALM_ARGS[@]}"
fi

# ── roles ───────────────────────────────────────────────────────────────────
ensure_role() {
  local role="$1" description="$2"
  if $KCADM get "roles/$role" -r "$REALM" >/dev/null 2>&1; then
    echo "role $role: exists"
  else
    echo "role $role: creating"
    $KCADM create roles -r "$REALM" -s "name=$role" -s "description=$description"
  fi
}
ensure_role "$REVIEWER_ROLE" "Asset TurnTable: reads the history of an asset and writes decisions in the Discord forum"
ensure_role "$VIEWER_ROLE" "Asset TurnTable: reads the history of an asset (decisions, comments, the team's messages)"

# ── client ──────────────────────────────────────────────────────────────────
# Public (an editor cannot keep a secret), sign-in by code only: no redirect, no password
# grant. The consent screen names the editor, so a code someone else started is not
# confirmed blindly.
CID=$(kc_get get clients -r "$REALM" -q "clientId=$CLIENT_ID" --fields id,clientId --format csv --noquotes | csv_id_by_name "$CLIENT_ID")
CLIENT_ARGS=(
  -s "clientId=$CLIENT_ID"
  -s "name=DyingStar editor (Asset TurnTable)"
  -s "description=Godot editor tools: sign-in by code (device authorization grant)"
  -s enabled=true
  -s protocol=openid-connect
  -s publicClient=true
  -s consentRequired=true
  -s standardFlowEnabled=false
  -s implicitFlowEnabled=false
  -s directAccessGrantsEnabled=false
  -s serviceAccountsEnabled=false
  -s fullScopeAllowed=false
  -s 'attributes."oauth2.device.authorization.grant.enabled"=true'
)
if [ -z "$CID" ]; then
  echo "client $CLIENT_ID: creating"
  $KCADM create clients -r "$REALM" "${CLIENT_ARGS[@]}"
else
  echo "client $CLIENT_ID: updating ($CID)"
  $KCADM update "clients/$CID" -r "$REALM" "${CLIENT_ARGS[@]}"
fi

# ── Roles in the editor's tokens ────────────────────────────────────────────
# No full scope: the editor's tokens carry only the realm roles mapped to its client,
# the two of the asset reviews, never another role of the realm. Without this mapping
# `realm_access` is missing from them, and the editor and service-social see a
# reviewer without any role. Adding a role already mapped changes nothing.
CID=$(kc_get get clients -r "$REALM" -q "clientId=$CLIENT_ID" --fields id,clientId --format csv --noquotes | csv_id_by_name "$CLIENT_ID")
for role in "$REVIEWER_ROLE" "$VIEWER_ROLE"; do
  rid=$($KCADM get "roles/$role" -r "$REALM" --fields id --format csv --noquotes | head -1)
  $KCADM create "clients/$CID/scope-mappings/realm" -r "$REALM" -f - <<JSON
[{"id":"$rid","name":"$role"}]
JSON
  echo "client $CLIENT_ID: role $role in its tokens"
done

# ── Discord identity provider ───────────────────────────────────────────────
# The image's own script, as on the players' realm: provider, no "review profile",
# user profile without first/last name.
KC_REALM="$REALM" /opt/keycloak/scripts/bootstrap-discord-idp.sh

# ── Discord-only login ──────────────────────────────────────────────────────
# Same function as nextcloud/scripts/bootstrap-keycloak.sh and the preprod role job
# (keycloak-managed/chart/templates/08-role-bootstrap-job.yaml, section 11).
KC="$KCADM"
# idp_only_login <realm> <idp alias> [client losing the password grant...]
idp_only_login() {
  local realm="$1" idp="$2" ex id prov name cfg rest
  shift 2
  "${KC}" get "identity-provider/instances/${idp}" -r "${realm}" >/dev/null 2>&1 \
    || { echo "idp-only: no IdP ${idp} in realm ${realm}, skipped"; return 0; }
  "${KC}" update "realms/${realm}" \
    -s registrationAllowed=false -s resetPasswordAllowed=false || return 1
  ex=$("${KC}" get authentication/flows/browser/executions -r "${realm}" \
        --fields id,providerId,displayName,level,authenticationConfig \
        --format csv --noquotes) || return 1
  local redir_id="" redir_cfg="" forms_id=""
  while IFS=, read -r id prov name lvl cfg rest; do
    case "${prov}" in identity-provider-redirector) redir_id="${id}"; redir_cfg="${cfg}";; esac
    [ "${name}" = "forms" ] && [ "${lvl}" = "0" ] && forms_id="${id}"
  done <<< "${ex}"
  [ -n "${redir_id}" ] && [ -n "${forms_id}" ] \
    || { echo "idp-only: unexpected browser flow in ${realm} (redirector='${redir_id}' forms='${forms_id}')"; return 1; }
  if [ -n "${redir_cfg}" ]; then
    "${KC}" update "authentication/config/${redir_cfg}" -r "${realm}" \
      -s "config.defaultProvider=${idp}" || return 1
  else
    "${KC}" create "authentication/executions/${redir_id}/config" -r "${realm}" \
      -s "alias=idp-only-${idp}" -s "config.defaultProvider=${idp}" || return 1
  fi
  "${KC}" update authentication/flows/browser/executions -r "${realm}" \
    -b "{\"id\":\"${forms_id}\",\"requirement\":\"DISABLED\"}" || return 1
  local c cid
  for c in "$@"; do
    cid=$("${KC}" get clients -r "${realm}" -q "clientId=${c}" --fields id \
          --format csv --noquotes | head -1)
    [ -n "${cid}" ] || continue
    "${KC}" update "clients/${cid}" -r "${realm}" -s directAccessGrantsEnabled=false || return 1
  done
  echo "idp-only: ${realm} -> ${idp} ok"
}
idp_only_login "$REALM" discord admin-cli

echo "tools realm ${REALM} ready"
