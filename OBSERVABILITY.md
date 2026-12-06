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

## Traces from the game to Keycloak

The game sends a W3C `traceparent` header on its HTTP calls (the token request, every call to a service) when the span it opened is sampled
(`traceSampleRatio`). **Traefik** (`tracing.sampleRate: 0`) and **Keycloak** (`tracing-sampler-type: parentbased_always_off`) never sample on their own:
they record spans only for requests whose header says "sampled", as children of the game's span, and export straight to Tempo (internal traffic, it
does not go through the public receiver and its allowlist). Result, checked on dev: one trace id holds the Traefik spans and about 80 Keycloak
spans (the token endpoint, the transactions, the SQL statements, the password hashing). A request marked "not sampled" leaves nothing in Tempo, and
with no tracing client the cost is nil, even when the observability stack is off.

Services do not take part yet (Express and Rust services have no tracing): the gap in a trace between Traefik and the answer is the service.

## Securing the OTLP endpoint without making it heavy

The endpoint takes data from the internet, so everything it receives is untrusted. Protection is **at the edge, with cheap in-memory layers**; a
player's token is never validated on each telemetry request (one request per signal every 5 to 15 s: CPU for no real benefit).

| | Status | Where |
|---|---|---|
| **Allowlist** (the most important: a client can send any label value, which is a cardinality attack on Prometheus and Loki) | **applied** (dev, preprod) | `applicationObservability` in `k8s-monitoring/<env>/values.yaml` |
| **Rate limit per source IP** (20 req/s, burst 100, 64 in flight) | **applied** (dev, preprod) | `k8s-monitoring/<env>/manifests/middleware-otlp-guard.yaml`, `ExtensionRef` on the `GRPCRoute` |
| **Size and memory guards** (1 MiB per message, memory limiter at 400 MiB) | **applied** (dev, preprod) | same `values.yaml` |
| TLS (`websecure` instead of `web`) | not applied | the route's `sectionName` |
| A write-only ingest key (`otelcol.auth.bearer`) | not applied | extractable from a client: a filter against scanners, not authentication |

What the allowlist does: only `service.name=DyingStar`, metrics `dyingstar.(client|server).*` and spans `(client|server).*` are kept; resource and datapoint attributes
are limited to a fixed set of keys, and every value outside its known set becomes `other` (`gpu.tier`, `ram.class`, `os.name`, `state`, `result`...). **A new legitimate
label or metric prefix must be added there too**, or it is silently dropped. Checked on the dev cluster with hostile payloads (other service, other metric name, random
label values, extra keys such as `session.id`, a 2 MiB message) and with the real client, which is untouched.

Caveats: behind a load balancer the source address may be the balancer's, so the rate limit then needs `ipStrategy`; in dev every client shares the Docker gateway's address.

## Known gaps

- The OTLP endpoint still has **no TLS** (preprod's route is on the plain `web` entrypoint) and no ingest key; the allowlist, rate limit and size guards are in place.
- Horizon's `[mesh] state` is parsed from a log line at query time; it should be real metrics (see `services/monitoring/docs`).
- Services' traces: none yet; the Godot server emits `server.player_spawn`.
- Loki's retention has been configured but its first deletions only happen after the compactor's first runs (10 minutes) plus the 2 h delete delay.
