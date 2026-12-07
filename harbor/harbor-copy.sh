#!/usr/bin/env bash
# Copy Harbor's data from dyingstarnode2 (home cluster) to the prod cluster
# (dyingstarnode4). Repeatable: run it once ahead of time, then again at the
# cutover with pushes frozen (only the delta is transferred). See MIGRATION.md.
#
#   1. registry blobs: rsync node2 → node4 over the public IPs, run on node2
#      with this machine's SSH agent forwarded (no key left on the nodes);
#   2. database `registry`: pg_dump on node2 (online) → restored into
#      `registry_new` on prod, then swapped with `registry` (the running
#      harbor-core only sees a dropped connection, Argo CD is not involved);
#   3. prod: flush redis, restart core / jobservice / registry.
#
# Usage: ./harbor-copy.sh   (SSH root on both nodes with this machine's key)
set -euo pipefail

SRC_CTX=dyingstar
DST_CTX=dyingstar-prod
NODE2=185.246.86.182
NODE4=213.246.57.140
NS=harbor
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10)

src() { kubectl --context "$SRC_CTX" -n "$NS" "$@"; }
dst() { kubectl --context "$DST_CTX" -n "$NS" "$@"; }

pv_path() { # pv_path <context> <pvc>
  local pv
  pv=$(kubectl --context "$1" -n "$NS" get pvc "$2" -o jsonpath='{.spec.volumeName}')
  kubectl --context "$1" get pv "$pv" -o jsonpath='{.spec.local.path}{.spec.hostPath.path}'
}

TMP=$(mktemp -d)
cleanup() { rm -rf "$TMP"; [ -n "${OWN_AGENT:-}" ] && ssh-agent -k >/dev/null; }
trap cleanup EXIT
# The rsync on node2 logs into node4 with this machine's key, through agent
# forwarding. No usable agent: start one just for this run.
if ! ssh-add -l >/dev/null 2>&1; then
  eval "$(ssh-agent -s)" >/dev/null; OWN_AGENT=1
  ssh-add -q
fi

echo "== 0/3 certificate (traefik-node2 acme.json → traefik/harbor-tls if newer)"
# Before the DNS switch, cert-manager on prod cannot renew (HTTP-01 lands on
# node2); traefik-node2 does. Keep the prod Secret on the newest certificate.
ssh "${SSH_OPTS[@]}" "root@$NODE2" 'cat /mnt/data/local-path-provisioner/pvc-*_traefik-node2_traefik-node2/acme.json' \
  > "$TMP/acme.json"
python3 - "$TMP/acme.json" "$TMP" <<'PY'
import base64, json, sys
d = json.load(open(sys.argv[1]))
c = [c for c in d["letsencrypt"]["Certificates"] if c["domain"]["main"] == "harbor.dyingstar-game.space"][0]
open(sys.argv[2] + "/node2.crt", "wb").write(base64.b64decode(c["certificate"]))
open(sys.argv[2] + "/node2.key", "wb").write(base64.b64decode(c["key"]))
PY
kubectl --context "$DST_CTX" -n traefik get secret harbor-tls -o jsonpath='{.data.tls\.crt}' | base64 -d > "$TMP/prod.crt"
end() { date -d "$(openssl x509 -noout -enddate -in "$1" | cut -d= -f2)" +%s; }
if [ "$(end "$TMP/node2.crt")" -gt "$(end "$TMP/prod.crt")" ]; then
  kubectl --context "$DST_CTX" -n traefik create secret tls harbor-tls \
    --cert="$TMP/node2.crt" --key="$TMP/node2.key" --dry-run=client -o yaml \
    | kubectl --context "$DST_CTX" apply -f -
  echo "   updated: $(openssl x509 -noout -enddate -in "$TMP/node2.crt")"
else
  echo "   kept: $(openssl x509 -noout -enddate -in "$TMP/prod.crt")"
fi

echo "== 1/3 registry blobs (rsync node2 → node4)"
SRC_DIR=$(pv_path "$SRC_CTX" harbor-registry)
DST_DIR=$(pv_path "$DST_CTX" harbor-registry)
[ -n "$SRC_DIR" ] && [ -n "$DST_DIR" ] || { echo "ERROR: registry PV path not found (prod Harbor deployed?)" >&2; exit 1; }
echo "   $NODE2:$SRC_DIR -> $NODE4:$DST_DIR"
ssh -A "${SSH_OPTS[@]}" "root@$NODE2" \
  "rsync -aHX --numeric-ids --delete --info=stats1 \
     -e 'ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new' \
     '$SRC_DIR/' 'root@$NODE4:$DST_DIR/'"

echo "== 2/3 database registry (pg_dump node2 → registry_new → registry on prod)"
src exec harbor-database-0 -- pg_dump -U postgres -d registry -Fc > "$TMP/registry.dump"
echo "   dump: $(du -h "$TMP/registry.dump" | cut -f1)"
dst exec harbor-database-0 -- psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q \
  -c "DROP DATABASE IF EXISTS registry_new WITH (FORCE)" -c "CREATE DATABASE registry_new"
dst exec -i harbor-database-0 -- pg_restore -U postgres -d registry_new --exit-on-error < "$TMP/registry.dump"
dst exec harbor-database-0 -- psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q <<'SQL'
ALTER DATABASE registry ALLOW_CONNECTIONS false;
SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'registry';
SELECT pg_sleep(2);
ALTER DATABASE registry RENAME TO registry_old;
ALTER DATABASE registry_new RENAME TO registry;
DROP DATABASE registry_old WITH (FORCE);
SQL
echo "   swapped"

echo "== 3/3 prod: flush redis, restart core / jobservice / registry"
dst exec harbor-redis-0 -- redis-cli FLUSHALL
dst delete pod -l 'app=harbor,component in (core,jobservice,registry)' --wait=false
dst rollout status deploy/harbor-core --timeout=300s
dst rollout status deploy/harbor-registry --timeout=300s
dst rollout status deploy/harbor-jobservice --timeout=300s

echo "== done. Check:"
echo "   curl --resolve harbor.dyingstar-game.space:443:$NODE4 https://harbor.dyingstar-game.space/api/v2.0/health"
