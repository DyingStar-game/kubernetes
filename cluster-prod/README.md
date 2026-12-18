# Cluster prod (kubeadm, Ikoula)

Dedicated cluster for `dyingstar-prod`, separate from the home cluster (`dyingstar`,
control plane at home). Kube-context: `dyingstar-prod`.

| Node | Public IP (iface) | Node IP (wg0) | Role |
|---|---|---|---|
| dyingstarnode3 | 109.238.11.20 (enp5s0) | 10.200.0.3 | control plane + workloads |
| dyingstarnode4 | 213.246.57.140 (enp5s0) | 10.200.0.4 | control plane + workloads |
| dyingstarcp1 | 178.170.13.187 (eth0, VPS) | 10.200.0.5 | control plane only (tainted) |

All three run CentOS Stream 10 (the VPS was upgraded in place from Stream 9 with
ELevate on 2026-12-01; Ikoula has no Stream 10 VPS image).

## Design

- **Node network**: full WireGuard mesh `wg0` (10.200.0.0/24, MTU 1420) between the
  three nodes. Each node also has an OPNsense peer (10.200.0.1, home), used only for
  admin and backups; nothing critical depends on the home link.
- **API endpoint**: `controlPlaneEndpoint: k8s-prod-api:8443`. Every node maps
  `k8s-prod-api` to 127.0.0.1 and runs HAProxy on 127.0.0.1:8443 in front of the
  three apiservers (`hosts/haproxy.cfg`). No VIP is possible: the nodes are on
  different public /24s.
- **etcd**: stacked on the three control planes (quorum 2/3).
- **CIDRs**: pods 10.244.0.0/16, services 10.120.0.0/16 (no overlap with the home
  cluster, wg or the home LAN).
- **Public firewall**: nftables table `inet public_guard` on the public iface only
  (`hosts/public-guard.nft`): SSH 22 with ban, UDP 51820, plus TCP 80/443 on
  dyingstarnode3/4 (Traefik, hostNetwork), and on dyingstarnode4 the LiveKit
  media (hostNetwork) and Horizon's WebTransport NodePort (30001/udp, chain `forward`). Inter-node traffic uses
  wg0 and is not filtered. firewalld is masked; never enable `nftables.service`
  (it flushes kube-proxy/Calico rules).

## Host preparation

```bash
# On the host, once: generate the WireGuard key (never leaves the host)
ssh root@<ip> 'dnf -y install wireguard-tools; install -d -m 700 /etc/wireguard; \
  (umask 077; wg genkey > /etc/wireguard/server.key); wg pubkey < /etc/wireguard/server.key'
# Add hosts/wireguard/wg0-<hostname>.conf with that public key in the other peers' files, then:
scp -r cluster-prod/hosts root@<ip>:/root/cluster-prod-hosts
ssh root@<ip> bash /root/cluster-prod-hosts/prepare-host.sh <hostname> <public-iface> [public-tcp-ports] [public-udp-ports] [public-udp-nodeports]
```

Arguments per node (public ports beyond 22/tcp and 51820/udp):

| Node | Command arguments | Why |
|---|---|---|
| dyingstarnode4 | `dyingstarnode4 enp5s0 "80, 443, 7881" "7882" "30001"` | Traefik (80, 443); LiveKit media, hostNetwork (7882/udp, ICE/TCP fallback 7881); Horizon WebTransport, NodePort 30001/udp (Horizon runs on this node: `externalTrafficPolicy: Local`) |
| dyingstarnode3 | `dyingstarnode3 enp5s0 "80, 443"` | Traefik |
| dyingstarcp1 | `dyingstarcp1 eth0` | control plane only |

To change only the firewall of a running node, without the rest of the script:
regenerate `/etc/nftables/public-guard.nft` with the same `sed` as the script
(the five `@…@` placeholders),
check it with `nft -c -f`, then load it with `nft -f` (atomic).

`prepare-host.sh` is idempotent. It handles the hostname, key-only SSH, SELinux
permissive, swap off, modules and sysctl (including `fs.aio-max-nr` for ScyllaDB and the UDP socket buffers `net.core.rmem_max`/`wmem_max` for QUIC and LiveKit), containerd 2.3.6, kubeadm/kubelet/kubectl
1.36.2, HAProxy, public-guard and wg0.

OPNsense side (instance `wg_k8s`): one peer per node, AllowedIPs `/32`, endpoint
`<public-ip>:51820`, keepalive 25.

## Cluster bootstrap (done 2026-12-01 on dyingstarnode4)

```bash
scp cluster-prod/kubeadm/kubeadm-init.yaml root@10.200.0.4:/root/
ssh root@10.200.0.4 kubeadm init --config /root/kubeadm-init.yaml --upload-certs
kubectl --context dyingstar-prod create -f https://raw.githubusercontent.com/projectcalico/calico/v3.31.3/manifests/tigera-operator.yaml
kubectl --context dyingstar-prod create -f cluster-prod/calico/custom-resources.yaml
```

Local kube-context `dyingstar-prod`: copy of `/etc/kubernetes/admin.conf` with the
server set to `https://10.200.0.4:6443` (through WireGuard). Rename the user to
`dyingstar-prod-admin` before merging: the home cluster's admin user is also called
`kubernetes-admin`, and on a name clash the merge keeps the first one.

Join another control plane (the uploaded certs expire after 2h, so re-upload first):

```bash
# --config is required: without it kubeadm picks the public IP as API address,
# which is not in the apiserver certificate.
ssh root@10.200.0.4 'kubeadm init phase upload-certs --upload-certs --config /root/kubeadm-init.yaml; kubeadm token create --ttl 1h --print-join-command'
```

Then fill `@TOKEN@`, `@CA_HASH@` and `@CERT_KEY@` in
`kubeadm/kubeadm-join-<hostname>.yaml` on the new node (never commit them) and run
`kubeadm join --config <file>`.
