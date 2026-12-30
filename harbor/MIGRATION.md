# Harbor: dyingstarnode2 → prod cluster (dyingstarnode4)

node2 (185.246.86.182) is cancelled on 2027-01-19. Harbor moves to the prod
cluster, same chart version (1.19.4), same secrets, data copied from node2.

| What | node2 (home cluster `dyingstar`) | node4 (cluster `dyingstar-prod`) |
|---|---|---|
| Argo CD app | argocd/preprod/infra/harbor-app.yaml | argocd/prod/infra/harbor-app.yaml |
| Exposure | traefik-node2, IngressRoute (harbor/manifests/) | Traefik Gateway listener `harbor` (harbor/manifests-prod/) |
| Registry blobs | `/mnt/data/local-path-provisioner/pvc-e0075be5-…_harbor_harbor-registry` | PVC `harbor/harbor-registry` under `/opt/local-path-provisioner` |
| Database | `harbor-database-0`, DB `registry` | same |

## Once, before (done 2026-12-01)

- Secrets `harbor-bootstrap` and `harbor-token-ca` copied from ns `harbor` of
  the home cluster to ns `harbor` of the prod cluster (same `secretKey`: the
  DB holds data encrypted with it).
- Current Let's Encrypt certificate copied from traefik-node2's `acme.json`
  to Secret `traefik/harbor-tls` (with the cert-manager issuer annotations),
  so the prod listener serves a valid certificate before the DNS switch.
  cert-manager renews it through HTTP-01 once the DNS points to 213.

  The first copy expires on 2027-01-17, two days after the cutover.
  traefik-node2 renews its own certificate about 30 days before expiry, so
  `harbor-copy.sh` copies it again whenever node2 has a newer one. Expect
  failed cert-manager renewals of `harbor-tls` on prod from about
  2026-12-18 until the DNS switch: the HTTP-01 challenge lands on node2.
  They are harmless, because the Secret keeps the valid certificate.

## Copy (repeatable: first copy now, final one at the cutover)

`harbor-copy.sh` (in this folder) does, from a machine with SSH to both nodes
(agent forwarding, no key left on the nodes):

0. certificate: copies traefik-node2's Let's Encrypt certificate to
   `traefik/harbor-tls` on prod if it expires later than the one there;
1. `rsync` of the registry blobs node2 → node4 over the public IPs
   (only the delta after the first run);
2. `pg_dump` of DB `registry` on node2 (online, consistent snapshot) and
   restore into the prod `harbor-database` (DB dropped and recreated);
3. restart of `harbor-core`, `harbor-jobservice`, `harbor-registry` and
   flush of `harbor-redis` on prod (cached sessions/metadata from the empty
   install).

Between copies, prod Harbor is a stale read-only copy: don't push to it.
Test it without touching DNS:
`curl --resolve harbor.dyingstar-game.space:443:213.246.57.140 https://harbor.dyingstar-game.space/api/v2.0/health`

## Cutover (planned around 2027-01-15)

1. Check no CI job is running (ARC runners idle).
2. Freeze pushes on node2: Harbor UI → Configuration → System Settings →
   **Repository Read Only**.
3. `./harbor-copy.sh` (final delta + DB).
4. Check on prod (`--resolve`): login, projects, pull of a recent image.
5. DNS `harbor.dyingstar-game.space` → 213.246.57.140 (Infomaniak).
6. node1 `/etc/hosts`: harbor entry → 213.246.57.140 (by the user, no SSH
   access to node1).
7. cert-manager: `kubectl --context dyingstar-prod -n traefik get certificate harbor-tls`;
   if a renewal failed before the DNS switch, trigger it again
   (`cmctl renew -n traefik harbor-tls`).
8. Read-only is copied with the DB: switch it off on the **prod** Harbor.
9. GitHub Actions runners (ARC, manual Helm releases, not in this repo):
   move them to dyingstarnode4 while they are idle, following
   `../github-runner/values/node4-prod/README.md`. This was already tried
   from 2026-12-01 to 12-07: the CI worked on node4.
10. Home cluster: delete the `harbor` app, then traefik-node2 and node2-dns
   (step 7 of the prod plan).

Rollback before step 5: nothing to do (node2 untouched apart from
read-only, switch it off). After step 5: DNS back to 185.246.86.182.
