#!/usr/bin/env bash
#
# Bootstrap the tools realm of the dev-shared Keycloak (auth.dev.dyingstar-game.space):
# the accounts the Godot editor's tools sign in with — today the Asset TurnTable, which
# writes the asset reviews through service-social (POST /api/asset-reviews).
#
#   - realm `dyingstar-tools`, login through Discord only (same SPI as the players' realm
#     of preprod, so a contributor uses the account they already have there);
#   - public client `dyingstar-editor`: sign-in by code (OAuth 2.0 device authorization
#     grant), no secret, a consent screen, short access tokens, refresh tokens rotated and
#     bounded by the session (7 days idle, 30 days at most);
#   - realm role `asset-reviewer`: who may write a decision, given by hand in the console.
#
# Why a realm of its own, and not the players' one: the editor keeps its refresh token on
# disk (the project's .godot/), and its sign-in can be started by anyone. A token of this
# realm has another issuer: every game service refuses it, service-social takes it on the
# asset reviews' writing only (ASSET_REVIEWS_OIDC_ISSUER).
#
# Everything runs through kcadm.sh *inside* the Keycloak pod, which must run the DyingStar
# image (keycloak/values-dev-shared.yaml): it carries the Discord provider and its script
# /opt/keycloak/scripts/bootstrap-discord-idp.sh. Idempotent: re-run it after changing a
# variable and it updates in place.
#
# Usage:
#   DISCORD_CLIENT_ID=xxx DISCORD_CLIENT_SECRET=yyy ./keycloak/scripts/bootstrap-tools-realm.sh
#
# The Discord application may be the players' one (secret `keycloak-discord` of
# dyingstar-preprod) or one of its own; either way add the redirect printed at the end.
#
set -euo pipefail

KUBE_CONTEXT="${KUBE_CONTEXT:-dyingstar}"
KC_NAMESPACE="${KC_NAMESPACE:-dyingstar-dev-shared}"
KC_RELEASE="${KC_RELEASE:-keycloak}"
KC_ADMIN_SECRET="${KC_ADMIN_SECRET:-keycloak-admin}"
KC_PUBLIC_URL="${KC_PUBLIC_URL:-https://auth.dev.dyingstar-game.space}"

REALM="${REALM:-dyingstar-tools}"
REALM_DISPLAY_NAME="${REALM_DISPLAY_NAME:-DyingStar Tools}"
CLIENT_ID="${CLIENT_ID:-dyingstar-editor}"
REVIEWER_ROLE="${REVIEWER_ROLE:-asset-reviewer}"

: "${DISCORD_CLIENT_ID:?set DISCORD_CLIENT_ID (Discord application client id)}"
: "${DISCORD_CLIENT_SECRET:?set DISCORD_CLIENT_SECRET (Discord application client secret)}"

KUBECTL=(kubectl --context="${KUBE_CONTEXT}" -n "${KC_NAMESPACE}")

echo "==> Reading the Keycloak admin credentials from secret/${KC_ADMIN_SECRET}"
KC_ADMIN_USER=$("${KUBECTL[@]}" get secret "${KC_ADMIN_SECRET}" -o jsonpath='{.data.KEYCLOAK_ADMIN}' | base64 -d)
KC_ADMIN_PASSWORD=$("${KUBECTL[@]}" get secret "${KC_ADMIN_SECRET}" -o jsonpath='{.data.KEYCLOAK_ADMIN_PASSWORD}' | base64 -d)

# By label, not `exec deploy/keycloak`: the bundled PostgreSQL carries the same
# name/instance labels (see nextcloud/scripts/bootstrap-keycloak.sh).
echo "==> Locating the Keycloak server pod"
KC_POD=$("${KUBECTL[@]}" get pod \
  -l "app.kubernetes.io/name=keycloak,app.kubernetes.io/instance=${KC_RELEASE},app.kubernetes.io/component=server" \
  --field-selector=status.phase=Running \
  -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)
if [ -z "${KC_POD}" ]; then
  echo "ERROR: no running Keycloak server pod for release ${KC_RELEASE} in ${KC_NAMESPACE}." >&2
  exit 1
fi
if ! "${KUBECTL[@]}" exec "${KC_POD}" -- test -x /opt/keycloak/scripts/bootstrap-discord-idp.sh 2>/dev/null; then
  echo "ERROR: pod ${KC_POD} does not run the DyingStar Keycloak image (no Discord provider script)." >&2
  echo "       Upgrade the release with keycloak/values-dev-shared.yaml first:" >&2
  echo "         helm upgrade --install --kube-context=${KUBE_CONTEXT} -n ${KC_NAMESPACE} \\" >&2
  echo "           ${KC_RELEASE} ./keycloak -f keycloak/values-dev-shared.yaml --reuse-values" >&2
  exit 1
fi

echo "==> Running kcadm inside ${KC_POD} (realm ${REALM})"
"${KUBECTL[@]}" exec -i "${KC_POD}" -- env \
  KC_ADMIN_USER="${KC_ADMIN_USER}" \
  KC_ADMIN_PASSWORD="${KC_ADMIN_PASSWORD}" \
  REALM="${REALM}" \
  REALM_DISPLAY_NAME="${REALM_DISPLAY_NAME}" \
  CLIENT_ID="${CLIENT_ID}" \
  REVIEWER_ROLE="${REVIEWER_ROLE}" \
  DISCORD_CLIENT_ID="${DISCORD_CLIENT_ID}" \
  DISCORD_CLIENT_SECRET="${DISCORD_CLIENT_SECRET}" \
  bash -s <<'REMOTE'
set -euo pipefail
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

$KCADM config credentials --server http://localhost:8080 --realm master \
  --user "$KC_ADMIN_USER" --password "$KC_ADMIN_PASSWORD"

# ── realm ───────────────────────────────────────────────────────────────────
# Tokens: 5 min access tokens; the refresh token the editor keeps lives as long as the
# session, 7 days without use and 30 days at most, and is rotated at each use (a stolen
# one used once makes the next use of either fail).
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
)
if $KCADM get "realms/$REALM" >/dev/null 2>&1; then
  echo "realm $REALM: updating"
  $KCADM update "realms/$REALM" "${REALM_ARGS[@]}"
else
  echo "realm $REALM: creating"
  $KCADM create realms -s "realm=$REALM" "${REALM_ARGS[@]}"
fi

# ── role ────────────────────────────────────────────────────────────────────
if $KCADM get "roles/$REVIEWER_ROLE" -r "$REALM" >/dev/null 2>&1; then
  echo "role $REVIEWER_ROLE: exists"
else
  echo "role $REVIEWER_ROLE: creating"
  $KCADM create roles -r "$REALM" -s "name=$REVIEWER_ROLE" \
    -s "description=Writes the Asset TurnTable's decisions in the Discord forum of asset reviews"
fi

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
  -s 'attributes."oauth2.device.authorization.grant.enabled"=true'
)
if [ -z "$CID" ]; then
  echo "client $CLIENT_ID: creating"
  $KCADM create clients -r "$REALM" "${CLIENT_ARGS[@]}"
else
  echo "client $CLIENT_ID: updating ($CID)"
  $KCADM update "clients/$CID" -r "$REALM" "${CLIENT_ARGS[@]}"
fi

# ── Discord identity provider ───────────────────────────────────────────────
# The image's own script, as on the players' realm: provider, no "review profile",
# user profile without first/last name.
KC_SERVER_URL=http://localhost:8080/ KC_REALM="$REALM" \
  KEYCLOAK_ADMIN="$KC_ADMIN_USER" KEYCLOAK_ADMIN_PASSWORD="$KC_ADMIN_PASSWORD" \
  DISCORD_CLIENT_ID="$DISCORD_CLIENT_ID" DISCORD_CLIENT_SECRET="$DISCORD_CLIENT_SECRET" \
  /opt/keycloak/scripts/bootstrap-discord-idp.sh

# ── Discord-only login ──────────────────────────────────────────────────────
# Same function as nextcloud/scripts/bootstrap-keycloak.sh and the preprod role job
# (keycloak-managed/preprod/08-role-bootstrap-job.yaml, section 11).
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

echo "done"
REMOTE

cat <<EOF

════════════════════════════════════════════════════════════════════════════════
The tools realm is configured.

  Realm            ${REALM}
  Issuer           ${KC_PUBLIC_URL}/realms/${REALM}
  Client id        ${CLIENT_ID} (public, sign-in by code)

Add this redirect to the Discord application (OAuth2 > Redirects):

  ${KC_PUBLIC_URL}/realms/${REALM}/broker/discord/endpoint

service-social takes this realm's tokens on the asset reviews' writing
(service-social/values-preprod.yaml, assetReviews.oidcIssuer):

  ${KC_PUBLIC_URL}/realms/${REALM}

A reviewer signs in once from the editor (that creates their user), then gets the
${REVIEWER_ROLE} role here (Users > <user> > Role mapping > Assign role):

  ${KC_PUBLIC_URL}/admin/master/console/#/${REALM}/users
════════════════════════════════════════════════════════════════════════════════
EOF
