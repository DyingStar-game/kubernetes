#!/usr/bin/env bash
# Prépare un serveur CentOS Stream 10 pour le cluster prod (kubeadm 1.36).
# Idempotent : peut être relancé sans risque.
#
# Usage (depuis la racine du repo) :
#   scp -r cluster-prod/hosts root@<ip-publique>:/root/cluster-prod-hosts
#   ssh root@<ip-publique> bash /root/cluster-prod-hosts/prepare-host.sh <hostname> <iface-publique> [ports-tcp-publics] [ports-udp-publics] [nodeports-udp-publics]
#
# ports-tcp-publics : ports ouverts en plus de 22 sur l'interface publique,
# ex. "80, 443" sur les nodes qui portent Traefik (dyingstarnode3/4), vide sur dyingstarcp1.
# ports-udp-publics : ports UDP ouverts en plus de 51820 (WireGuard), ex. "7882"
# pour le média de LiveKit sur dyingstarnode4. Seulement pour un pod en
# hostNetwork (chaîne input) : un NodePort passe par la chaîne forward, fermée.
# nodeports-udp-publics : NodePorts UDP ouverts dans la chaîne forward, ex. "30001"
# pour le WebTransport d'Horizon sur dyingstarnode4. kube-proxy a déjà fait le
# DNAT vers le pod : la règle porte sur le port d'origine (ct original proto-dst).
# Valeurs par node : cluster-prod/README.md.
#
# Prérequis : /etc/wireguard/server.key existe déjà (clé générée sur le serveur,
# jamais copiée ailleurs) et wireguard/wg0-<hostname>.conf existe dans ce dossier.
set -euo pipefail

NAME=${1:?hostname}
IFACE=${2:?interface publique (ex. enp5s0)}
PUBLIC_TCP=${3:-}
if [ -n "$PUBLIC_TCP" ]; then
  PUBLIC_TCP_RULE="tcp dport { $PUBLIC_TCP } accept"
else
  PUBLIC_TCP_RULE="# no public TCP service on this node"
fi
PUBLIC_UDP=${4:-}
if [ -n "$PUBLIC_UDP" ]; then
  PUBLIC_UDP_RULE="udp dport { $PUBLIC_UDP } accept"
else
  PUBLIC_UDP_RULE="# no public UDP service on this node"
fi
PUBLIC_NODEPORT_UDP=${5:-}
if [ -n "$PUBLIC_NODEPORT_UDP" ]; then
  PUBLIC_NODEPORT_RULE="meta l4proto udp ct original proto-dst { $PUBLIC_NODEPORT_UDP } counter accept"
else
  PUBLIC_NODEPORT_RULE="# no public UDP NodePort on this node"
fi
DIR=$(cd "$(dirname "$0")" && pwd)

K8S_VERSION=1.36.2
CONTAINERD_VERSION=2.3.6

test -f /etc/wireguard/server.key || { echo "/etc/wireguard/server.key manquant" >&2; exit 1; }
test -f "$DIR/wireguard/wg0-$NAME.conf" || { echo "wg0-$NAME.conf manquant" >&2; exit 1; }
ip link show "$IFACE" >/dev/null

echo "== hostname"
hostnamectl set-hostname "$NAME"

echo "== SSH : clé uniquement (00- pour être lu avant les fichiers de l'hébergeur)"
install -m 600 "$DIR/sshd-00-hardening.conf" /etc/ssh/sshd_config.d/00-hardening.conf
sshd -t
systemctl reload sshd

echo "== SELinux permissive (comme dyingstarnode3)"
setenforce 0 2>/dev/null || true
sed -ri 's/^SELINUX=.*/SELINUX=permissive/' /etc/selinux/config

echo "== swap off"
swapoff -a
sed -ri '/^[^#].*\sswap\s/ s/^/#/' /etc/fstab

echo "== modules et sysctl"
# br_netfilter vit dans kernel-modules-extra sur el10 (absent des images VPS)
dnf -y -q install "kernel-modules-extra-$(uname -r)" kernel-modules-extra
printf '%s\n' overlay br_netfilter ipip > /etc/modules-load.d/k8s.conf
for m in overlay br_netfilter ipip; do modprobe "$m"; done
cat > /etc/sysctl.d/90-k8s.conf <<'EOF'
net.ipv4.ip_forward                 = 1
net.bridge.bridge-nf-call-iptables  = 1
net.bridge.bridge-nf-call-ip6tables = 1
# ScyllaDB (service-persistence) : chaque shard réserve des requêtes d'I/O
# asynchrones. Avec la valeur par défaut (65536), Scylla peut refuser de
# démarrer (« Could not setup Async I/O »). Valeur recommandée par Scylla.
fs.aio-max-nr                       = 1048576
# Tampons UDP : QUIC (WebTransport d'Horizon) et le média de LiveKit demandent
# des tampons de socket de plusieurs Mio ; le noyau plafonne à 208 Kio par défaut
# (LiveKit le signale au démarrage). Valeur conseillée par quic-go.
net.core.rmem_max                   = 7500000
net.core.wmem_max                   = 7500000
EOF
sysctl -q --system

echo "== NetworkManager ne gère pas les interfaces Calico"
cat > /etc/NetworkManager/conf.d/calico.conf <<'EOF'
[keyfile]
unmanaged-devices=interface-name:cali*;interface-name:tunl*;interface-name:vxlan.calico;interface-name:vxlan-v6.calico;interface-name:wireguard.cali;interface-name:wg-v6.cali
EOF
systemctl reload NetworkManager

echo "== journal systemd persistant (/var/log/journal, lu par Alloy nodeLogs)"
# CentOS Stream 10 garde le journal en RAM (/run/log/journal) tant que
# /var/log/journal n'existe pas : rien après un reboot, et Alloy ne lit que
# /var/log (montage varlog du logs-collector).
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/00-dyingstar.conf <<'EOF'
[Journal]
Storage=persistent
SystemMaxUse=1G
EOF
if [ ! -d /var/log/journal ]; then
  mkdir -p /var/log/journal
  systemd-tmpfiles --create --prefix /var/log/journal
  systemctl restart systemd-journald
  journalctl --flush
fi

echo "== dépôts"
curl -fsSL -o /etc/yum.repos.d/docker-ce.repo https://download.docker.com/linux/centos/docker-ce.repo
cat > /etc/yum.repos.d/kubernetes.repo <<'EOF'
[kubernetes]
name=Kubernetes
baseurl=https://pkgs.k8s.io/core:/stable:/v1.36/rpm/
enabled=1
gpgcheck=1
gpgkey=https://pkgs.k8s.io/core:/stable:/v1.36/rpm/repodata/repomd.xml.key
exclude=kubelet kubeadm kubectl cri-tools kubernetes-cni
EOF

echo "== paquets"
dnf -y -q install --disableexcludes=kubernetes \
  "containerd.io-$CONTAINERD_VERSION" \
  "kubelet-$K8S_VERSION" "kubeadm-$K8S_VERSION" "kubectl-$K8S_VERSION" \
  wireguard-tools haproxy nftables conntrack-tools iproute-tc

echo "== containerd (cgroup systemd)"
# Restart only when the config is (re)written: the script may run on a node
# that already runs pods.
if ! grep -q 'SystemdCgroup = true' /etc/containerd/config.toml 2>/dev/null; then
  containerd config default > /etc/containerd/config.toml
  sed -i 's/SystemdCgroup = false/SystemdCgroup = true/' /etc/containerd/config.toml
  grep -q 'SystemdCgroup = true' /etc/containerd/config.toml
  systemctl enable containerd
  systemctl restart containerd
fi
systemctl enable --now containerd
systemctl enable kubelet

echo "== HAProxy local : k8s-prod-api:8443 -> les 3 apiservers"
install -m 644 "$DIR/haproxy.cfg" /etc/haproxy/haproxy.cfg
haproxy -c -q -f /etc/haproxy/haproxy.cfg
grep -q 'k8s-prod-api' /etc/hosts || echo '127.0.0.1 k8s-prod-api' >> /etc/hosts
# Prod nodes resolve each other on their wg0 IPs (kubeadm preflight checks the hostname)
for entry in "10.200.0.3 dyingstarnode3" "10.200.0.4 dyingstarnode4" "10.200.0.5 dyingstarcp1"; do
  grep -q " ${entry#* }\$" /etc/hosts || echo "$entry" >> /etc/hosts
done
systemctl enable --now haproxy
systemctl reload haproxy

echo "== pare-feu public-guard sur $IFACE (jamais nftables.service)"
install -d /etc/nftables
sed -e "s/@IFACE@/$IFACE/g" -e "s/@PUBLIC_TCP_RULE@/$PUBLIC_TCP_RULE/" \
  -e "s/@PUBLIC_UDP_RULE@/$PUBLIC_UDP_RULE/" -e "s/@PUBLIC_NODEPORT_RULE@/$PUBLIC_NODEPORT_RULE/" \
  "$DIR/public-guard.nft" > /etc/nftables/public-guard.nft
sed "s/@IFACE@/$IFACE/g" "$DIR/public-guard.service" > /etc/systemd/system/public-guard.service
nft -c -f /etc/nftables/public-guard.nft
systemctl daemon-reload
systemctl enable public-guard
nft -f /etc/nftables/public-guard.nft
systemctl start public-guard
systemctl disable --now nftables 2>/dev/null || true
systemctl disable --now cockpit.socket 2>/dev/null || true
systemctl mask --now firewalld

echo "== WireGuard wg0"
install -m 600 "$DIR/wireguard/wg0-$NAME.conf" /etc/wireguard/wg0.conf
systemctl enable wg-quick@wg0
if ip link show wg0 >/dev/null 2>&1; then
  wg syncconf wg0 <(wg-quick strip wg0)
  wg set wg0 private-key /etc/wireguard/server.key
else
  systemctl start wg-quick@wg0
fi

echo "== OK $NAME : $(wg show wg0 public-key) / $(ip -br a show wg0 | awk '{print $3}')"
