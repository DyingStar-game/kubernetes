#!/bin/bash
#
# update-npc-world.sh — Met à jour tout ce qui fait vivre les habitants (foule, PNJ,
#                       politique, entreprises, économie de la foule) sur la stack k3d
#                       locale, puis réimporte le monde d'ARES.
#
# Rejouable : une image déjà à jour vient du cache de docker, et l'import n'écrase pas ce
# que quelqu'un a changé à la main. Aucune donnée n'est effacée.
#
# Usage : ./scripts_linux/update-npc-world.sh
#
# Le serveur de jeu et le client Godot sont à relancer ensuite, à la main.

set -euo pipefail
cd "$(dirname "$0")/.."

NS=dyingstar
SEED=seeds/tarsis_3-ares.json

# L'ordre compte : social connaît les règles que le simulateur et les PNJ lui demandent.
for target in social universesimulator npc npc-client horizon-data; do
  ./scripts_linux/build-and-deploy.sh "$target"
done

echo "🌍 Import du monde ($SEED)..."
report=$(kubectl -n "$NS" exec deploy/service-universesimulator -- ./universesimulator import "$SEED")
echo "$report"

# Le client des PNJ retente ses postes toutes les 5 minutes : repartir à neuf évite l'attente.
kubectl -n "$NS" rollout restart deploy/service-npc-cluster-client
kubectl -n "$NS" rollout status deploy/service-npc-cluster-client --timeout=300s

# Le panneau ne sert qu'à administrer : son échec n'empêche pas de jouer.
./scripts_linux/build-and-deploy.sh dyingstar-admin || echo "⚠️  Panneau d'administration non mis à jour (sans effet en jeu)."

echo ""
kubectl -n "$NS" get pods
echo ""
echo "✅ Services à jour et monde importé."
echo "   Il reste à relancer le serveur de jeu, puis le client Godot."
