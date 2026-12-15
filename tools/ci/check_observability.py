#!/usr/bin/env python3
"""Checks the observability files of this repository, without a cluster.

What it catches (each one has already happened, or nearly):
  - a dashboard that is not valid JSON, has duplicate panel ids, or uses a `${ds_x}` datasource variable it never defines;
  - a dashboard that is not listed in grafana/dashboards/kustomization.yaml (never provisioned), or listed but missing;
  - a values file that does not parse, or that was emptied;
  - dev and preprod drifting apart: the OTLP receiver's guards (allowlist, limits), Prometheus' receivers and scrape jobs
    must be the same in both, otherwise something tested in dev is not what preprod runs.

Usage: python3 tools/ci/check_observability.py   (from the repository root; exit code 1 on any problem)
"""
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
problems: list[str] = []


def fail(msg: str) -> None:
    problems.append(msg)


def load_yaml(path: Path):
    try:
        return yaml.safe_load(path.read_text())
    except Exception as exc:  # noqa: BLE001
        fail(f"{path.relative_to(ROOT)}: does not parse ({exc})")
        return None


def check_dashboards() -> None:
    folder = ROOT / "grafana" / "dashboards"
    files = sorted(folder.glob("*.json"))
    uids: dict[str, str] = {}
    for path in files:
        rel = path.relative_to(ROOT)
        try:
            d = json.loads(path.read_text())
        except Exception as exc:  # noqa: BLE001
            fail(f"{rel}: not valid JSON ({exc})")
            continue
        for key in ("uid", "title", "panels"):
            if key not in d:
                fail(f"{rel}: missing `{key}`")
        if d.get("uid") in uids:
            fail(f"{rel}: uid {d['uid']!r} already used by {uids[d['uid']]}")
        uids[d.get("uid", "")] = str(rel)
        ids = [p["id"] for p in d.get("panels", []) if "id" in p]
        if len(ids) != len(set(ids)):
            fail(f"{rel}: duplicate panel ids")
        defined = {v["name"] for v in d.get("templating", {}).get("list", [])}
        used = set(re.findall(r"\$\{(ds_[a-z_]+)\}", path.read_text()))
        for name in sorted(used - defined):
            fail(f"{rel}: uses ${{{name}}} but no variable `{name}` is defined")
    kust = load_yaml(folder / "kustomization.yaml") or {}
    listed = {f for g in kust.get("configMapGenerator", []) for f in g.get("files", [])}
    for name in sorted({p.name for p in files} - listed):
        fail(f"grafana/dashboards/{name}: not listed in kustomization.yaml, so it is never provisioned")
    for name in sorted(listed - {p.name for p in files}):
        fail(f"grafana/dashboards/kustomization.yaml: lists {name}, which does not exist")


def check_values_parse() -> None:
    for path in sorted(ROOT.glob("*/values*.yaml")) + sorted(ROOT.glob("k8s-monitoring/*/values.yaml")):
        data = load_yaml(path)
        if not data:  # nothing but comments, or nothing at all
            fail(f"{path.relative_to(ROOT)}: is EMPTY")


def get(d, *keys):
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def check_parity() -> None:
    dev = load_yaml(ROOT / "k8s-monitoring/dev/values.yaml") or {}
    pre = load_yaml(ROOT / "k8s-monitoring/preprod/values.yaml") or {}
    a, b = dev.get("applicationObservability"), pre.get("applicationObservability")
    if a != b:
        for key in sorted(set(a or {}) | set(b or {})):
            if (a or {}).get(key) != (b or {}).get(key):
                fail(f"k8s-monitoring: applicationObservability.{key} differs between dev and preprod "
                     "(the guards on the public receiver must be identical)")
    guards = get(a, "metrics", "transforms", "resource")
    for signal in ("logs", "traces"):
        if guards is None or get(a, signal, "transforms", "resource") != guards:
            fail(f"k8s-monitoring/dev: the {signal} resource allowlist is not the metrics one")
    dp, pp = load_yaml(ROOT / "prometheus/values-dev.yaml") or {}, load_yaml(ROOT / "prometheus/values-preprod.yaml") or {}
    for label, getter in (
        ("server.extraFlags", lambda d: sorted(get(d, "server", "extraFlags") or [])),
        ("otlp.promote_resource_attributes", lambda d: get(d, "serverFiles", "prometheus.yml", "otlp", "promote_resource_attributes")),
        ("scrape jobs", lambda d: sorted(j["job_name"] for j in (yaml.safe_load(d.get("extraScrapeConfigs", "[]")) or []))),
    ):
        if getter(dp) != getter(pp):
            fail(f"prometheus: {label} differs between dev and preprod")


def main() -> int:
    check_dashboards()
    check_values_parse()
    check_parity()
    for p in problems:
        print(f"ERROR {p}")
    print(f"{len(problems)} problem(s)" if problems else "observability files: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
