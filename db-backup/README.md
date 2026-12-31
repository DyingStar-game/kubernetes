# db-backup — daily database dumps onto TrueNAS + ZFS snapshots

Logical backups of the databases that live on node-local storage (`local-path`),
written to a TrueNAS NFS dataset whose ZFS snapshots keep the history.

```
19:30  CronJobs (Europe/Paris)      → write today's dumps into the dataset
20:00  TrueNAS daily snapshot task  → freezes them                        ✅
```

| Release | Namespace | Deployed by | Backs up |
|---|---|---|---|
| `db-backup` + `values-preprod.yaml` | `dyingstar-preprod` | ArgoCD `argocd/preprod/infra/db-backup-app.yaml` | 10 CNPG clusters, `service-resourcesdynamic-postgresql`, ScyllaDB keyspace `dyingstar` |
| `db-backup` + `values-dev-shared.yaml` | `dyingstar-dev-shared` | ArgoCD (`argocd/preprod/infra/db-backup-dev-shared-app.yaml`) | PostGIS `planets` (+ roles), Keycloak `keycloak` |
| `db-backup` + `values-prod.yaml` (cluster `dyingstar-prod`) | `dyingstar-prod` | ArgoCD prod `argocd/prod/infra/db-backup-app.yaml` | Keycloak `keycloak`, `resourcesdynamic-db` (CNPG), ScyllaDB keyspace `dyingstar` of `service-persistence`, **SFTP** mode (§ Destination sftp) |

## Layout on the NAS

```
/mnt/storage1/dyingstar/db-backups/          ← dataset storage1/dyingstar/db-backups
├── preprod/                                 ← PV of the preprod release
│   ├── postgresql/<name>/<name>-<UTC ts>.dump
│   └── scylladb/dyingstar-<UTC ts>.tar.gz
│       scylladb/dyingstar-schema-<UTC ts>.cql
└── dev-shared/                              ← PV of the dev-shared release
    └── postgresql/postgis/postgis-<UTC ts>.dump
        postgresql/postgis/postgis-globals-<UTC ts>.sql
```

- `.dump` files are `pg_dump -Fc` (custom format, compressed). Each one is
  checked with `pg_restore --list` before it is renamed from `.part`, so a file
  without `.part` is a complete dump.
- The ScyllaDB tarball holds `<table>-<uuid>/snapshots/db-backup-<ts>/*` from
  `nodetool snapshot`. The snapshot is cleared on the node right after.
- After a successful Scylla backup, **all** snapshots of the keyspace are cleared
  (`scylla.clearAutoSnapshots`). That includes Scylla's auto-snapshots, taken on
  every TRUNCATE/DROP and never cleaned up otherwise (1039 / 390 MB had piled
  up). They still cover a bad TRUNCATE during the day, until 19:30.
- Files older than `keepDays` (7) are deleted by the jobs. Anything older is
  only in the ZFS snapshots.

## 1. TrueNAS setup (once)

### 1.1 Dataset + directories

Dataset `storage1/dyingstar/db-backups`:
- preset **Generic**, ACL **POSIX**;
- compression `lz4`. The dumps are already compressed, so lz4 just skips them.

Each release mounts its own sub-directory, so create both of them:

```bash
# TrueNAS shell
mkdir -p /mnt/storage1/dyingstar/db-backups/preprod /mnt/storage1/dyingstar/db-backups/dev-shared
```

### 1.2 NFS share

Shares → UNIX (NFS) → Add:

| Setting | Value |
|---|---|
| Path | `/mnt/storage1/dyingstar/db-backups` |
| Networks / Hosts | the LAN nodes only (`192.168.20.210`, `192.168.20.211`), as for the other dyingstar shares |
| Maproot User / Group | `root` / `root`, because the jobs write as root |

### 1.3 Periodic Snapshot Tasks

Data Protection → Periodic Snapshot Tasks → Add, all on
`storage1/dyingstar/db-backups`, recursive. All three must fire **after 19:30**,
in the same timezone as the CronJobs (`Europe/Paris`).

| Naming schema | Schedule (cron) | Lifetime |
|---|---|---|
| `daily-%Y-%m-%d_%H-%M` | `0 20 * * *` | 14 days |
| `weekly-%Y-%m-%d_%H-%M` | `15 20 * * 0` | 8 weeks |
| `monthly-%Y-%m-%d_%H-%M` | `30 20 1 * *` | 6 months |

Give each task its **own naming schema**. Snapshots of different tasks that
share a schema get pruned by the shortest lifetime.

Expected volume: about 20 MB/day for preprod PostgreSQL, about 25 MB for
Scylla and about 145 MB for PostGIS. That is around 1.3 GB of live files
(7 days), plus whatever the snapshots retain.

### Snapshot ≠ backup

The snapshots live in the same pool as the data. They protect against deletion
and overwrites, not against losing the pool. Add a TrueNAS **Replication Task**
to another machine if one is available.

## 2. Install / run

```bash
# dev-shared: ArgoCD application `db-backup-dev-shared` (project infra), nothing to run.
# preprod: ArgoCD application `db-backup` (project infra), nothing to run.

# Run a backup now instead of waiting for 19:30
kubectl -n dyingstar-preprod create job --from=cronjob/db-backup-postgres db-backup-manual-$(date +%s)
kubectl -n dyingstar-preprod create job --from=cronjob/db-backup-scylla   db-backup-manual-scylla-$(date +%s)
kubectl -n dyingstar-preprod logs -f job/<name>
```

No Secret to create: the jobs reuse the existing database credentials (CNPG
`*-db-auth` / `keycloak-db-secret`, `service-resourcesdynamic-postgresql`,
`postgis-auth`). Scylla credentials are read inside the Scylla pod itself.

**Adding a database**: append a target to `postgres.targets` in the values file
of its namespace. See the comments in `values.yaml`.

**Job failure**: a failing database does not stop the others, but the Job ends
in `Failed` (no retry) with its logs kept:
`kubectl get jobs -n dyingstar-preprod -l app.kubernetes.io/name=db-backup`.

## 3. Restore

First get the file. The latest ones are under
`/mnt/storage1/dyingstar/db-backups/<env>/…`; older ones are under
`/mnt/storage1/dyingstar/db-backups/.zfs/snapshot/<snapshot>/<env>/…` (TrueNAS
shell, or `scp` from it).

### 3.1 CNPG cluster (e.g. weather)

Restore as the local superuser inside the primary pod. Object ownership is kept
because the dump was taken by the database owner.

```bash
kubectl -n dyingstar-preprod exec -i weather-db-1 -c postgres -- \
  pg_restore -d weather --clean --if-exists --exit-on-error \
  < weather-20261130T183000Z.dump
```

Scale the service using the database down first if it writes continuously.

### 3.2 service-resourcesdynamic

```bash
kubectl -n dyingstar-preprod exec -i deploy/service-resourcesdynamic-postgresql -- \
  pg_restore -U resources_dynamic -d resources_dynamic --clean --if-exists \
  < resourcesdynamic-<ts>.dump
```

### 3.3 PostGIS

```bash
# roles first (errors on roles that already exist are harmless)
kubectl -n dyingstar-dev-shared exec -i deploy/dev-services-postgis -- \
  sh -c 'psql -U "$POSTGRES_USER" -d postgres' < postgis-globals-<ts>.sql
kubectl -n dyingstar-dev-shared exec -i deploy/dev-services-postgis -- \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d planets --clean --if-exists' < postgis-<ts>.dump
```

### 3.4 ScyllaDB

1. If the keyspace or table is gone, recreate the schema first:
   ```bash
   kubectl -n dyingstar-preprod exec -i deploy/service-persistence-scylladb -c scylladb -- \
     sh -c 'cqlsh -u "$SCYLLA_USER" -p "$SCYLLA_PASSWORD"' < dyingstar-schema-<ts>.cql
   ```
   If the table still exists, `TRUNCATE dyingstar.items;` instead, which empties
   it before loading.
2. Find the **current** table directory. Its UUID changes when the table is
   recreated:
   ```bash
   kubectl -n dyingstar-preprod exec deploy/service-persistence-scylladb -c scylladb -- \
     ls /var/lib/scylla/data/dyingstar/
   ```
3. Copy the sstables from the tarball into that table's `upload/` directory,
   then load them:
   ```bash
   mkdir r && tar -xzf dyingstar-<ts>.tar.gz -C r
   kubectl -n dyingstar-preprod exec -i deploy/service-persistence-scylladb -c scylladb -- \
     tar -xf - -C /var/lib/scylla/data/dyingstar/items-<current uuid>/upload --strip-components=3 \
     < <(tar -cf - -C r items-<old uuid>/snapshots/db-backup-<ts>)
   kubectl -n dyingstar-preprod exec deploy/service-persistence-scylladb -c scylladb -- \
     nodetool refresh dyingstar items
   ```

## Destination sftp (prod cluster)

The prod cluster is not on the home LAN: an NFS mount would cross the
WireGuard tunnel, and a hard mount can hang processes on a prod node when the
home link drops. With `destination: sftp`:

- `pg-dump` runs as an **init container** and writes into an emptyDir (same
  script, same `pg_restore --list` check);
- the `ship` container (rclone) copies `postgresql/` to `<sftp.path>/postgresql/`
  on TrueNAS, then deletes the remote dumps older than `keepDays`;
- ScyllaDB, same pattern: `scylla-backup` (snapshot, schema, tar.gz) then
  `ship` run as init containers, and `ship` copies `scylladb/` to
  `<sftp.path>/scylladb/`. The `clear-snapshots` container comes last: the
  snapshots of the keyspace are cleared only once the archive is on TrueNAS,
  as in nfs mode;
- a cut tunnel only fails the Job (connect timeout 15 s); a failed dump fails
  the init container, so nothing is shipped that day;
- no PV/PVC is rendered.

TrueNAS side (once): directory `/mnt/storage1/dyingstar/db-backups/prod`,
owned by the SFTP user `etcd-backup` (the etcd backup's user, see
`cluster-prod/etcd-backup/README.md`), inside the `db-backups` dataset so the
daily snapshot at 20:00 covers it. Secret `db-backup-sftp` in the release
namespace (keys `id_ed25519`, `known_hosts`), copied from
`kube-system/etcd-backup-sftp` on the prod cluster, never committed.

