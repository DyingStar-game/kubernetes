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
| Logs (pods, clients) | Loki (`service_name`, `container`, `namespace`) | **72 h in dev, 7 days in preprod** (compactor retention, 2 h delete delay), with ingestion limits (8 MB/s, 3 MB/s per stream) |
| Metrics | Prometheus | 15 days |
| Traces | Tempo | 48 h |

Prometheus has the remote-write receiver (cluster metrics from Alloy), the OTLP receiver and `otlp-deltatocumulative` (clients send deltas, so
all the players of one machine class add up). Only the **bounded** resource attributes are promoted to labels
(`prometheus/values-*.yaml`, `otlp.promote_resource_attributes`).

## What is scraped

Nodes, cadvisor, kube-state-metrics, Traefik, cert-manager, CoreDNS, `service-monitoring` (Horizon events), the nine CNPG databases
(`cnpg` job, port 9187), Keycloak (`keycloak` job, management port 9000, with user-event metrics), ScyllaDB (`scylladb` job, 9180), LiveKit
(`prometheus_port`), the Redis of LiveKit and the Valkey of social (a `redis_exporter` container, `metrics.enabled`), and the services
(`/metrics` on port 9464, never on the API port: branch `feat/service-metrics-scrape`, merge **after** the services release), and the Mosquitto
chat broker (an exporter reading its `$SYS` topics; in `jwt` mode through ONE static account of go-auth's `files` backend that may read `$SYS/#`
and nothing else, players still go through the `jwt` backend first).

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

## Securing the OTLP endpoint without making it heavy

The endpoint takes data from the internet, so treat everything it receives as untrusted, and protect it **at the edge, with cheap in-memory
layers**. Never validate a player's token on every telemetry request: a client sends one request per signal every 5 to 15 seconds, so that
would cost CPU in the collector for no real benefit.

1. **TLS** (`websecure` instead of `web`): one handshake per long-lived gRPC connection, negligible.
2. **A write-only ingest key** (`otelcol.auth.bearer` on the Alloy receiver, sent as a header by the game). It is extractable from a client, so it is a filter against
   scanners and not authentication; rotate it per build or per environment.
3. **Rate limit per source IP** at Traefik (`rateLimit` and `inFlightReq` middlewares: an in-memory token bucket, microseconds). Legitimate use is well under 1 request/s.
4. **An allowlist on the receiver**: keep only the metric names `dyingstar.client.*` / `dyingstar.server.*` and a fixed set of attribute keys
   (`otelcol.processor.filter` / `transform`). This matters most: a client can send *any* label value, which is a cardinality attack on Prometheus.
5. **Size and memory guards**: `max_recv_msg_size` on the receiver, `otelcol.processor.memory_limiter`; Loki already has ingestion limits.

Check that Traefik's Gateway API support accepts the middleware as a filter of a `GRPCRoute`; if not, put the limits on a dedicated entrypoint.

## Known gaps

- None of the above is applied yet: the OTLP endpoint is public with **no authentication or rate limit**, and preprod's route is on the plain `web` entrypoint.
- Horizon's `[mesh] state` is parsed from a log line at query time; it should be real metrics (see `services/monitoring/docs`).
- Services' traces: none yet; the Godot server emits `server.player_spawn`.
- Loki's retention has been configured but its first deletions only happen after the compactor's first runs (10 minutes) plus the 2 h delete delay.
