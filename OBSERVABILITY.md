# Observability of the platform

```
 Godot clients ──OTLP/gRPC──► Traefik (otlp.<domain>) ──► Alloy receiver ─┬─ metrics ─► Prometheus  (OTLP receiver, deltas summed)
 Godot servers ──OTLP/gRPC─────────────────────────────────────────────────┤  logs ────► Loki
 (metrics, spans only)                                                       └─ traces ──► Tempo
 pods / nodes / Traefik / CNPG / Keycloak / LiveKit / Redis / ScyllaDB ──scrape──► Prometheus     pod logs ──Alloy──► Loki
                                                                    Grafana: Prometheus + Loki + Tempo, dashboards from grafana/dashboards
```

**Dev is frugal on purpose**: the stack is a separate ArgoCD set (`root-observability`), not part of the default sets, and the optional
exporters (Redis, LiveKit, Godot server) are off in dev. **Preprod** enables them. Everything here is applied to dev and preprod alike,
except the switches that say otherwise.

## What lands where

| | Where | Kept |
|---|---|---|
| Logs (pods, clients) | Loki (`service_name`, `container`, `namespace`) | no retention yet: **set one** (10 Gi volume) |
| Metrics | Prometheus | 15 days |
| Traces | Tempo | 48 h |

Prometheus has the remote-write receiver (cluster metrics from Alloy), the OTLP receiver and `otlp-deltatocumulative` (clients send deltas, so
all the players of one machine class add up). Only the **bounded** resource attributes are promoted to labels
(`prometheus/values-*.yaml`, `otlp.promote_resource_attributes`).

## What is scraped

Nodes, cadvisor, kube-state-metrics, Traefik, cert-manager, CoreDNS, `service-monitoring` (Horizon events), the nine CNPG databases
(`cnpg` job, port 9187), Keycloak (`keycloak` job, management port 9000, with user-event metrics), ScyllaDB (`scylladb` job, 9180), LiveKit
(`prometheus_port`), the Redis of LiveKit and the Valkey of social (a `redis_exporter` container, `metrics.enabled`), and the services
(`/metrics` on port 9464, never on the API port: branch `feat/service-metrics-scrape`, merge **after** the services release).

## Dashboards (`grafana/dashboards`, provisioned by the sidecar)

| Dashboard | For |
|---|---|
| Plateforme | cluster, Traefik traffic, application services, databases, Keycloak, LiveKit, caches, ScyllaDB, game (Horizon) |
| Télémétrie client | fleet health from the players who enabled telemetry, by game state and bounded machine classes |
| Joueur | everything known about one account id (logs and spans) |
| Serveurs Godot | meshing (from Horizon's `[mesh] state` log), pods, tick and arrivals (from the server's metrics) |

Edit the JSON in the repository, not in the UI: a change made in Grafana is lost when the pod restarts.

## Rules

- **Labels are bounded.** Never a user, session, machine model or raw URL. Route *templates* only.
- **Charts are neutral by default.** An exporter or a scrape annotation is opt-in (`metrics.enabled`, `podAnnotations`) and enabled per environment.
- **No alerts for now** (Alertmanager is off). Dashboards only.
- Test a PromQL/LogQL/TraceQL query on real or synthetic series with the exact names and labels before committing a dashboard.

## Known gaps

- The OTLP endpoint is public and has **no authentication or rate limit**; preprod's route is on the plain `web` entrypoint. Fix before opening it widely.
- Mosquitto has no metrics (in `jwt` mode an exporter cannot read `$SYS`; a failing sidecar would make the pod not Ready).
- Horizon's `[mesh] state` is parsed from a log line at query time; it should be real metrics (see `services/monitoring/docs`).
- Services' traces: none yet; the Godot server emits `server.player_spawn`.
