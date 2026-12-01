# etcd backup (prod cluster)

`cronjob.yaml` runs daily at 19:45 Europe/Paris on one control-plane node:
`etcdctl snapshot save` → `etcdutl snapshot status` → gzip, 7 days kept in
`/var/backups/etcd` on that node, then SFTP to TrueNAS
`/mnt/storage1/dyingstar/db-backups/etcd-prod` (30 days, plus the dataset's
ZFS snapshots). No NFS mount through WireGuard: a cut tunnel only fails the
upload, the local copy is already there.

Manual run: `kubectl --context dyingstar-prod -n kube-system create job etcd-backup-manual --from=cronjob/etcd-backup`

## TrueNAS side (once)

1. Dataset directory: `mkdir -p /mnt/storage1/dyingstar/db-backups/etcd-prod`
   (inside `db-backups`, so the existing periodic snapshot tasks cover it).
2. Credentials → Users → Add `etcd-backup`:
   - home directory `/mnt/storage1/dyingstar/db-backups/etcd-prod`, owner of it
   - shell `bash` (sftp-server is started through the login shell)
   - no password login; SSH public key, restricted to SFTP:
     `restrict,command="/usr/lib/openssh/sftp-server" ssh-ed25519 AAAA... etcd-backup@dyingstar-prod`
3. System → Services → SSH running (key auth).
4. OPNsense, interface `wg_k8s`: allow 10.200.0.3-5 → 192.168.20.68 TCP 22.

Secret `kube-system/etcd-backup-sftp` (prod cluster, never committed):
`id_ed25519` (private key) and `known_hosts` (`ssh-keyscan -t ed25519 192.168.20.68`).

## Restore (whole control plane lost)

Snapshot restore rebuilds a **new** etcd cluster from one file; every member
must be restored from the same snapshot.

```bash
# on each control-plane node: stop the static pods
mkdir -p /root/manifests-off && mv /etc/kubernetes/manifests/{etcd,kube-apiserver}.yaml /root/manifests-off/
gunzip -k etcd-<node>-<time>.db.gz
mv /var/lib/etcd /var/lib/etcd.broken-$(date +%F)

# per node, with its own name and IP (dyingstarnode3 10.200.0.3, dyingstarnode4 10.200.0.4, dyingstarcp1 10.200.0.5)
etcdutl snapshot restore etcd-<node>-<time>.db \
  --data-dir /var/lib/etcd \
  --name <node> \
  --initial-advertise-peer-urls https://<ip>:2380 \
  --initial-cluster dyingstarnode3=https://10.200.0.3:2380,dyingstarnode4=https://10.200.0.4:2380,dyingstarcp1=https://10.200.0.5:2380 \
  --initial-cluster-token dyingstar-prod-restore-$(date +%F)

# then on every node
mv /root/manifests-off/*.yaml /etc/kubernetes/manifests/
```

`etcdutl` is not installed on the nodes: take it from the etcd release matching
the cluster (`etcd-v3.6.8-linux-amd64.tar.gz` on github.com/etcd-io/etcd
releases). This procedure has not been rehearsed yet: test it on a throwaway
kubeadm node before relying on it.
