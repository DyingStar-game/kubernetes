#!/usr/bin/env python3
"""Rapport d'écarts preprod → prod.

Rend chaque Application Argo CD des deux environnements (argocd/preprod/**,
argocd/prod/**) telle qu'elle sera une fois `develop` promue dans `main`, applique
les écarts déclarés dans rules.yaml et liste ce qui reste : ce sont les
modifications pas encore reportées en prod (ou les écarts voulus qui n'ont pas
encore été déclarés). Une modification commune faite dans `develop` n'est donc
pas un écart : elle est listée à part, dans ce que la promotion changera en prod
(la prod rendue depuis `main`, comparée à la prod rendue depuis `develop`).

    python3 -I scripts/env-drift/env_drift.py                  # rapport Markdown sur stdout
    python3 -I scripts/env-drift/env_drift.py --override develop=WORKTREE
                                    # la preprod lue dans l'arbre de travail courant
    python3 -I scripts/env-drift/env_drift.py --json out.json  # + écarts en JSON (CI)

Code de sortie : 0 sans écart non déclaré, 1 sinon, 2 en cas d'erreur.
Voir scripts/env-drift/README.md.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules.yaml")
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "env-drift")
OUR_REPO = re.compile(r"github\.com[/:]dyingstar-game/kubernetes(\.git)?/?$", re.I)
ENVS = ("preprod", "prod")
WORKTREE = "WORKTREE"


class Error(Exception):
    pass


def run(cmd, cwd=None, inp=None):
    p = subprocess.run(cmd, cwd=cwd, input=inp, capture_output=True, text=True)
    if p.returncode != 0:
        raise Error(f"{' '.join(cmd)}: {p.stderr.strip()[-2000:]}")
    return p.stdout


# ─── Révisions du dépôt ──────────────────────────────────────────────────────

class Trees:
    """Extrait le dépôt à une révision donnée (branche, tag, sha)."""

    def __init__(self, overrides, tmp, cache=None, notes=None):
        self.overrides = overrides
        self.tmp = tmp
        self.cache = {} if cache is None else cache  # partagé entre les vues : sha → dossier
        self.notes = [] if notes is None else notes

    def default_branch(self):
        try:
            ref = run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], ROOT).strip()
            return ref.split("/", 1)[1]
        except Error:
            return "main"

    def resolve(self, rev):
        """Révision Argo CD → (libellé, sha ou WORKTREE)."""
        rev = rev or "HEAD"
        branch = self.default_branch() if rev == "HEAD" else rev
        if branch in self.overrides:
            target = self.overrides[branch]
            if target == WORKTREE:
                return branch, WORKTREE
            return branch, run(["git", "rev-parse", target], ROOT).strip()
        for cand in (f"origin/{branch}", branch):
            try:
                return branch, run(["git", "rev-parse", "--verify", "--quiet", cand + "^{commit}"], ROOT).strip()
            except Error:
                continue
        if branch == "develop":
            note = "La branche `develop` n'existe pas encore : la preprod est lue dans `main`."
            if note not in self.notes:
                self.notes.append(note)
            return self.resolve("main")
        raise Error(f"révision introuvable : {rev}")

    def path(self, rev):
        label, sha = self.resolve(rev)
        if sha == WORKTREE:
            return ROOT
        if sha not in self.cache:
            dest = os.path.join(self.tmp, "tree-" + sha[:12])
            os.makedirs(dest)
            archive = subprocess.run(["git", "archive", sha], cwd=ROOT, capture_output=True, check=True).stdout
            subprocess.run(["tar", "-x", "-C", dest], input=archive, check=True)
            self.cache[sha] = dest
        return self.cache[sha]


# ─── Lecture des Applications ────────────────────────────────────────────────

def env_root_revision(trees, env):
    """Révision suivie par la racine de l'environnement (argocd/root-<env>.yaml)."""
    with open(os.path.join(ROOT, "argocd", f"root-{env}.yaml")) as f:
        for doc in yaml.safe_load_all(f):
            if doc and doc.get("kind") == "Application":
                src = doc["spec"].get("source") or doc["spec"]["sources"][0]
                return src.get("targetRevision", "HEAD")
    raise Error(f"argocd/root-{env}.yaml : pas d'Application")


def load_apps(trees, env):
    base = trees.path(env_root_revision(trees, env))
    apps = {}
    for f in sorted(glob.glob(os.path.join(base, "argocd", env, "**", "*.yaml"), recursive=True)):
        with open(f) as fh:
            for doc in yaml.safe_load_all(fh):
                if not doc or doc.get("kind") != "Application":
                    continue
                spec = doc["spec"]
                sources = spec.get("sources") or [spec["source"]]
                # Les app-of-apps (racines) ne déploient que d'autres Applications.
                deployed = [s for s in sources if "ref" not in s]
                if deployed and all(OUR_REPO.search(s["repoURL"]) and s.get("path", "").startswith("argocd/")
                                    for s in deployed):
                    continue
                apps[doc["metadata"]["name"]] = {
                    "file": os.path.relpath(f, base),
                    "sources": sources,
                    "namespace": spec.get("destination", {}).get("namespace", ""),
                }
    return apps


# ─── Rendu ───────────────────────────────────────────────────────────────────

def cached_clone(url, rev):
    key = hashlib.sha1(f"{url}@{rev}".encode()).hexdigest()[:16]
    dest = os.path.join(CACHE, "git", key)
    if not os.path.isdir(dest):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        run(["git", "clone", "--quiet", "--depth", "1", "--branch", rev, url, dest + ".tmp"])
        os.rename(dest + ".tmp", dest)
    return dest


def cached_chart(repo, chart, version):
    dest = os.path.join(CACHE, "charts", re.sub(r"[^A-Za-z0-9._-]", "_", f"{repo}_{chart}_{version}"))
    if not os.path.isdir(dest):
        tmp = dest + ".tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        run(["helm", "pull", chart, "--repo", repo, "--version", version, "--untar", "--untardir", tmp])
        os.rename(tmp, dest)
    return os.path.join(dest, chart)


def helm_template(chart_dir, release, namespace, helm, refs, tmp):
    cmd = ["helm", "template", release, chart_dir, "--namespace", namespace or "default",
           "--kube-version", "1.34.0"]
    cmd.append("--skip-crds" if helm.get("skipCrds") else "--include-crds")
    for vf in helm.get("valueFiles", []):
        if vf.startswith("$"):
            ref, rel = vf[1:].split("/", 1)
            if ref not in refs:
                raise Error(f"valueFile {vf} : source ref `{ref}` absente")
            path = os.path.join(refs[ref], rel)
        else:
            path = os.path.join(chart_dir, vf)
        if not os.path.isfile(path):
            if helm.get("ignoreMissingValueFiles"):
                continue
            raise Error(f"valueFile introuvable : {vf}")
        cmd += ["-f", path]
    inline = helm.get("valuesObject") or (yaml.safe_load(helm["values"]) if helm.get("values") else None)
    if inline:
        fd, path = tempfile.mkstemp(suffix=".yaml", dir=tmp)
        with os.fdopen(fd, "w") as f:
            yaml.safe_dump(inline, f)
        cmd += ["-f", path]
    return run(cmd)


def read_directory(path, recurse):
    if os.path.isfile(os.path.join(path, "kustomization.yaml")):
        return run(["kubectl", "kustomize", path])
    pattern = os.path.join(path, "**", "*") if recurse else os.path.join(path, "*")
    out = []
    for f in sorted(glob.glob(pattern, recursive=recurse)):
        if f.endswith((".yaml", ".yml", ".json")) and os.path.isfile(f):
            with open(f) as fh:
                out.append(fh.read())
    return "\n---\n".join(out)


RENDERED = {}


def render_app(name, app, trees, tmp, release_name=None):
    """Comme _render_app, mais ne rend qu'une fois une même Application aux mêmes révisions."""
    revs = tuple(trees.resolve(s.get("targetRevision")) for s in app["sources"] if OUR_REPO.search(s["repoURL"]))
    key = (name, release_name, json.dumps(app["sources"], sort_keys=True), app["namespace"], revs)
    if key not in RENDERED:
        RENDERED[key] = _render_app(name, app, trees, tmp, release_name)
    return RENDERED[key]


def _render_app(name, app, trees, tmp, release_name=None):
    """→ (texte YAML rendu, versions {libellé: valeur}).

    release_name : nom de release Helm par défaut (sinon le nom de l'Application,
    comme Argo CD). Sert à rendre la preprod sous le nom de la prod quand les
    deux Applications ne portent pas le même nom (`pairs`)."""
    refs, versions, texts = {}, {}, []
    for s in app["sources"]:
        if "ref" in s:
            if not OUR_REPO.search(s["repoURL"]):
                raise Error(f"{name} : ref sur un dépôt externe non géré ({s['repoURL']})")
            refs[s["ref"]] = trees.path(s.get("targetRevision"))
    for s in app["sources"]:
        if "ref" in s and "path" not in s:
            continue
        helm = s.get("helm", {})
        release = helm.get("releaseName", release_name or name)
        if "chart" in s:
            versions[f"chart {s['chart']}"] = s["targetRevision"]
            chart_dir = cached_chart(s["repoURL"], s["chart"], s["targetRevision"])
            texts.append(helm_template(chart_dir, release, app["namespace"], helm, refs, tmp))
            continue
        if OUR_REPO.search(s["repoURL"]):
            src_dir = os.path.join(trees.path(s.get("targetRevision")), s["path"])
        else:
            versions[f"source {s['repoURL'].rstrip('/').split('/')[-1]}/{s['path']}"] = s["targetRevision"]
            src_dir = os.path.join(cached_clone(s["repoURL"], s["targetRevision"]), s["path"])
        if not os.path.isdir(src_dir):
            raise Error(f"{name} : dossier introuvable {s['path']}")
        if os.path.isfile(os.path.join(src_dir, "Chart.yaml")):
            texts.append(helm_template(src_dir, release, app["namespace"], helm, refs, tmp))
        else:
            texts.append(read_directory(src_dir, s.get("directory", {}).get("recurse", False)))
    return "\n---\n".join(texts), versions


# ─── Normalisation et comparaison ────────────────────────────────────────────

def parse(text, namespace):
    """Texte YAML → {"Kind/namespace/name": objet}."""
    out = {}
    for doc in yaml.safe_load_all(text):
        if not isinstance(doc, dict) or "kind" not in doc:
            continue
        items = doc.get("items", []) if doc["kind"].endswith("List") else [doc]
        for d in items:
            meta = d.get("metadata") or {}
            ns = meta.get("namespace") or namespace
            out[f"{d['kind']}/{ns}/{meta.get('name', '?')}"] = d
    return out


def extract_images(obj, path="", found=None):
    """Retire les clés `image` (chaînes) et les renvoie : {chemin: image}."""
    found = {} if found is None else found
    if isinstance(obj, dict):
        for k in list(obj):
            if k == "image" and isinstance(obj[k], str):
                found[path + ".image" if path else "image"] = obj.pop(k)
            else:
                extract_images(obj[k], f"{path}.{k}" if path else k, found)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            label = v.get("name", i) if isinstance(v, dict) else i
            extract_images(v, f"{path}[{label}]", found)
    return found


def by_name(lst):
    if lst and all(isinstance(x, dict) and "name" in x for x in lst):
        names = [x["name"] for x in lst]
        if len(set(names)) == len(names):
            return {x["name"]: x for x in lst}
    return None


def deep_diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            p = f"{path}.{k}" if path else str(k)
            if k not in a:
                yield p, None, b[k]
            elif k not in b:
                yield p, a[k], None
            else:
                yield from deep_diff(a[k], b[k], p)
    elif isinstance(a, list) and isinstance(b, list):
        na, nb = by_name(a), by_name(b)
        if na is not None and nb is not None:
            for k in sorted(set(na) | set(nb), key=str):
                p = f"{path}[{k}]"
                if k not in na:
                    yield p, None, nb[k]
                elif k not in nb:
                    yield p, na[k], None
                else:
                    yield from deep_diff(na[k], nb[k], p)
        elif len(a) == len(b):
            for i, (x, y) in enumerate(zip(a, b)):
                yield from deep_diff(x, y, f"{path}[{i}]")
        else:
            yield path, a, b
    elif a != b:
        yield path, a, b


PATH_TOKEN = re.compile(r"([^.\[\]]+)|\[([^\]]+)\]")


def path_tokens(path):
    return [("key", k) if k else ("item", i) for k, i in PATH_TOKEN.findall(path)]


def pop_path(obj, path):
    """Retire et renvoie la valeur au chemin (`a.b[nom].c`), None si absente."""
    tokens = path_tokens(path)
    parent = obj
    for kind, tok in tokens[:-1]:
        parent = step(parent, kind, tok)
        if parent is None:
            return None
    kind, tok = tokens[-1]
    if kind == "key" and isinstance(parent, dict):
        return parent.pop(tok, None)
    if kind == "item" and isinstance(parent, list):
        for i, x in enumerate(parent):
            if isinstance(x, dict) and x.get("name") == tok:
                return parent.pop(i)
    return None


def put_path(obj, path, value):
    """Place `value` au chemin ; `[nom]` ajoute l'élément à la liste."""
    tokens = path_tokens(path)
    parent = obj
    for (kind, tok), (nkind, _) in zip(tokens[:-1], tokens[1:]):
        nxt = step(parent, kind, tok)
        if nxt is None and kind == "key":
            nxt = parent[tok] = [] if nkind == "item" else {}
        parent = nxt
    kind, tok = tokens[-1]
    if kind == "key":
        parent[tok] = value
    else:
        parent.append(value)


def step(obj, kind, tok):
    if kind == "key":
        return obj.get(tok) if isinstance(obj, dict) else None
    if isinstance(obj, list):
        return next((x for x in obj if isinstance(x, dict) and x.get("name") == tok), None)
    return None


def prune_empty(obj, path):
    """Supprime la liste ou le dict au chemin s'il est devenu vide."""
    tokens = path_tokens(path)
    parent = obj
    for kind, tok in tokens[:-1]:
        parent = step(parent, kind, tok)
        if parent is None:
            return
    kind, tok = tokens[-1]
    if kind == "key" and isinstance(parent, dict) and parent.get(tok) in ([], {}):
        del parent[tok]


def glob_match(pattern, value):
    """Motif où seul `*` est joker (les crochets des chemins restent littéraux)."""
    return re.fullmatch(".*".join(re.escape(p) for p in pattern.split("*")), value) is not None


def resource_match(pattern, resource):
    """`Kind/nom`, ou `Kind/namespace/nom` si le motif a deux `/` (ressource
    au format `Kind/namespace/nom` du rapport)."""
    kind, _, name = resource.split("/", 2)
    target = resource if pattern.count("/") >= 2 else f"{kind}/{name}"
    return glob_match(pattern, target)


class Rules:
    def __init__(self, path):
        with open(path) as f:
            r = yaml.safe_load(f) or {}
        self.replace = [(re.compile(p), s) for p, s in r.get("replace", [])]
        self.pairs = r.get("pairs", {})
        self.only = {"preprod": r.get("only_preprod", {}), "prod": r.get("only_prod", {})}
        self.ignore_global = r.get("ignore", [])
        self.apps = r.get("apps", {})
        for app in self.apps.values():
            for m in app.get("move", []):
                if m.get("env") not in ENVS or not m.get("from") or not m.get("to") or not m.get("why"):
                    raise Error(f"rules.yaml : `move` incomplet (env, resource, from, to, why) : {m}")
        for rule in self.ignore_global + [i for a in self.apps.values() for i in a.get("ignore", [])]:
            if bool(rule.get("why")) == bool(rule.get("todo")):
                raise Error(f"rules.yaml : une règle a soit `why` (écart voulu), soit `todo` (à reporter) : {rule}")

    def normalize(self, text):
        for pat, sub in self.replace:
            text = pat.sub(sub, text)
        return text

    def apply_moves(self, app, env, docs):
        """Déplace des sous-arbres avant comparaison (même objet à deux endroits)."""
        for m in self.apps.get(app, {}).get("move", []):
            if m["env"] != env:
                continue
            for res, doc in docs.items():
                if resource_match(m.get("resource", "*"), res):
                    value = pop_path(doc, m["from"])
                    if value is not None:
                        put_path(doc, m["to"], value)
                        prune_empty(doc, m["from"].rsplit("[", 1)[0] if m["from"].endswith("]") else m["from"])

    def declared(self, app, resource, path):
        """→ ("why"|"todo", texte) si l'écart est déclaré, sinon None."""
        for rule in self.ignore_global + self.apps.get(app, {}).get("ignore", []):
            if resource_match(rule.get("resource", "*"), resource) and glob_match(rule.get("path", "*"), path):
                return ("todo", rule["todo"]) if rule.get("todo") else ("why", rule["why"])
        return None


def short(v, limit=140):
    s = json.dumps(v, ensure_ascii=False, sort_keys=True) if not isinstance(v, str) else v
    s = s.replace("\n", "⏎")
    return s if len(s) <= limit else s[:limit] + "…"


def compare(name_pre, name_prod, apps, rules, trees, tmp):
    pre_text, pre_versions = render_app(name_pre, apps["preprod"][name_pre], trees["preprod"], tmp, name_prod)
    prod_text, prod_versions = render_app(name_prod, apps["prod"][name_prod], trees["prod"], tmp)
    pre = parse(rules.normalize(pre_text), rules.normalize(apps["preprod"][name_pre]["namespace"]))
    prod = parse(prod_text, apps["prod"][name_prod]["namespace"])
    rules.apply_moves(name_prod, "preprod", pre)
    rules.apply_moves(name_prod, "prod", prod)

    versions = []
    for k in sorted(set(pre_versions) | set(prod_versions)):
        if pre_versions.get(k) != prod_versions.get(k):
            versions.append((k, pre_versions.get(k), prod_versions.get(k)))

    undeclared, declared, todo = [], [], []
    for res in sorted(set(pre) | set(prod)):
        a, b = pre.get(res), prod.get(res)
        img_a = extract_images(a) if a else {}
        img_b = extract_images(b) if b else {}
        kind_name = res.split("/")[0] + "/" + res.split("/", 2)[2]
        for p in sorted(set(img_a) & set(img_b)):
            if img_a[p] != img_b[p]:
                versions.append((f"image {kind_name} {p}", img_a.get(p), img_b.get(p)))
        diffs = [("(ressource)", a, None)] if b is None else [("(ressource)", None, b)] if a is None \
            else list(deep_diff(a, b))
        for path, va, vb in diffs:
            decl = rules.declared(name_prod, res, path)
            entry = {"resource": res, "path": path, "preprod": va if path != "(ressource)" else ("présente" if va else None),
                     "prod": vb if path != "(ressource)" else ("présente" if vb else None)}
            if decl is None:
                undeclared.append(entry)
            else:
                (todo if decl[0] == "todo" else declared).append(dict(entry, note=decl[1]))
    return {"undeclared": undeclared, "declared": declared, "todo": todo, "versions": versions}


def promotion_diff(name, apps_now, apps_next, tree_now, tree_next, tmp):
    """Ce que la promotion changera en prod : prod rendue depuis `main` → depuis `develop`."""
    now_text = render_app(name, apps_now[name], tree_now, tmp)[0] if name in apps_now else ""
    next_text = render_app(name, apps_next[name], tree_next, tmp)[0] if name in apps_next else ""
    now = parse(now_text, apps_now.get(name, apps_next.get(name))["namespace"])
    nxt = parse(next_text, apps_next.get(name, apps_now.get(name))["namespace"])
    out = []
    for res in sorted(set(now) | set(nxt)):
        a, b = now.get(res), nxt.get(res)
        if a is None or b is None:
            out.append({"resource": res, "path": "(ressource)", "now": "présente" if a else None,
                        "next": "présente" if b else None})
            continue
        out += [{"resource": res, "path": p, "now": va, "next": vb} for p, va, vb in deep_diff(a, b)]
    return out


# ─── Rapport ─────────────────────────────────────────────────────────────────

def git_log(trees, a, b):
    """Commits de `b` absents de `a`. Une branche lue dans l'arbre de travail est
    prise à HEAD (en CI : le commit de merge de la PR)."""
    try:
        x, y = (sha if sha != WORKTREE else run(["git", "rev-parse", "HEAD"], ROOT).strip()
                for _, sha in (trees.resolve(a), trees.resolve(b)))
        if x == y:
            return []
        return run(["git", "log", "--oneline", "--no-merges", f"{x}..{y}"], ROOT).splitlines()
    except Error:
        return []


def pending_promotion(trees):
    return git_log(trees, "main", "develop")


def flat_undeclared(result):
    return sorted(f"{a}|{e['resource']}|{e['path']}" for a, r in result["apps"].items()
                  for e in r.get("undeclared", []))


def markdown(result, notes, promotion, promo, baseline=None):
    L = []
    undeclared = {a: r["undeclared"] for a, r in result["apps"].items() if r.get("undeclared")}
    n_und = sum(len(v) for v in undeclared.values())
    L.append("## Écarts preprod → prod\n")
    if baseline is not None:
        now = set(flat_undeclared(result))
        before = set(baseline.get("undeclared", []))
        added, fixed = sorted(now - before), sorted(before - now)
        if added:
            L.append(f"> ⚠️ **Cette PR ajoute {len(added)} écart(s) non déclaré(s)** : à reporter dans "
                     "l'autre environnement, ou à déclarer dans `scripts/env-drift/rules.yaml` s'ils sont voulus.\n")
            L += [f"> - `{x.replace('|', ' · ')}`" for x in added[:30]]
            L.append("")
        else:
            L.append("> ✅ Cette PR n'ajoute aucun écart non déclaré.\n")
        if fixed:
            L.append(f"> Elle en résout {len(fixed)}.\n")
    L += [f"> {n}" for n in notes]
    if notes:
        L.append("")
    L.append(f"- **{n_und}** écart(s) non déclaré(s) dans **{len(undeclared)}** composant(s) commun(s)")
    L.append(f"- **{len(result['only']['preprod'])}** composant(s) seulement en preprod, "
             f"**{len(result['only']['prod'])}** seulement en prod (non déclarés)")
    n_todo = sum(len(r.get("todo", [])) for r in result["apps"].values())
    L.append(f"- **{n_todo}** écart(s) connu(s) à reporter plus tard (`todo`)")
    n_promo = sum(len(v) for v in promo["apps"].values())
    L.append(f"- **{len(promotion)}** commit(s) dans `develop` pas encore dans `main`"
             f" ({n_promo} changement(s) en prod à la promotion)\n")

    L.append("### 1. Écarts non déclarés\n")
    if not undeclared:
        L.append("Aucun.\n")
    for app, entries in sorted(undeclared.items()):
        L.append(f"<details><summary><b>{app}</b> — {len(entries)} écart(s)</summary>\n")
        L.append("| Ressource | Chemin | preprod | prod |\n|---|---|---|---|")
        for e in entries[:200]:
            L.append(f"| `{e['resource']}` | `{e['path']}` | {' | '.join(cells(e['preprod'], e['prod']))} |")
        if len(entries) > 200:
            L.append(f"| … | {len(entries) - 200} de plus | | |")
        L.append("\n</details>\n")
    errors = {a: r["error"] for a, r in result["apps"].items() if r.get("error")}
    if errors:
        L.append("**Rendu impossible :**\n")
        L += [f"- `{a}` : {short(e, 300)}" for a, e in sorted(errors.items())]
        L.append("")

    L.append("### 2. Versions différentes (charts, sources, images)\n")
    rows = [(a, k, p, q) for a, r in sorted(result["apps"].items()) for k, p, q in r.get("versions", [])]
    if rows:
        L.append("| Composant | Élément | preprod | prod |\n|---|---|---|---|")
        L += [f"| {a} | `{k}` | {cell(p)} | {cell(q)} |" for a, k, p, q in rows]
    else:
        L.append("Aucune.")
    L.append("")

    L.append("### 3. Présents d'un seul côté\n")
    for env, label in (("preprod", "Seulement en preprod (pas encore en prod ?)"), ("prod", "Seulement en prod")):
        items = result["only"][env]
        L.append(f"**{label} :** " + (", ".join(f"`{a}`" for a in items) if items else "aucun"))
    declared_only = [(a, w) for env in ENVS for a, w in result["declared_only"][env].items()]
    if declared_only:
        L.append("\n<details><summary>Déclarés comme propres à un environnement</summary>\n")
        L += [f"- `{a}` : {w}" for a, w in declared_only]
        L.append("\n</details>")
    L.append("")

    L.append("### 4. À reporter plus tard (déclaré `todo` dans rules.yaml)\n")
    todos = {}
    for a, r in sorted(result["apps"].items()):
        for e in r.get("todo", []):
            todos.setdefault((a, e["note"]), []).append(e)
    if todos:
        for (a, note), entries in todos.items():
            L.append(f"- **{a}** — {note} ({len(entries)} écart(s) : "
                     + ", ".join(f"`{e['resource'].split('/')[0]}/{e['resource'].split('/', 2)[2]}`"
                                 + ("" if e["path"] == "(ressource)" else f" `{e['path']}`") for e in entries[:6])
                     + (" …" if len(entries) > 6 else "") + ")")
    else:
        L.append("Rien.")
    L.append("")

    n_decl = {a: len(r["declared"]) for a, r in result["apps"].items() if r.get("declared")}
    L.append("### 5. Écarts voulus (déclarés `why` dans rules.yaml)\n")
    L.append(", ".join(f"{a} ({n})" for a, n in sorted(n_decl.items())) or "Aucun.")
    L.append("")

    L.append("### 6. Promotion en attente (`develop` → `main`)\n")
    L.append("Ce n'est pas un écart : ces modifications sont dans `develop` et arriveront en prod avec "
             "la PR « Promotion vers la prod ». Les sections 1 à 5 comparent déjà la prod *après* promotion.\n")
    if promotion:
        L.append("```")
        L += promotion[:100]
        L.append("```")
    if promo["back"]:
        L.append("\n**Dans `main` mais pas dans `develop`** (correctif de prod à reporter dans `develop`) :\n")
        L.append("```")
        L += promo["back"][:100]
        L.append("```")
    if promo["apps"]:
        L.append("\n**Ce que la promotion changera en prod** (rendu de `main` → rendu de `develop`) :\n")
        for app, entries in sorted(promo["apps"].items()):
            L.append(f"<details><summary><b>{app}</b> — {len(entries)} changement(s)</summary>\n")
            L.append("| Ressource | Chemin | prod actuelle | après promotion |\n|---|---|---|---|")
            for e in entries[:200]:
                L.append(f"| `{e['resource']}` | `{e['path']}` | {' | '.join(cells(e['now'], e['next']))} |")
            if len(entries) > 200:
                L.append(f"| … | {len(entries) - 200} de plus | | |")
            L.append("\n</details>\n")
    if promo["errors"]:
        L.append("**Rendu impossible :**\n")
        L += [f"- `{a}` : {short(e, 300)}" for a, e in sorted(promo["errors"].items())]
    if not (promotion or promo["back"] or promo["apps"] or promo["errors"]):
        L.append("Rien à promouvoir.")
    return "\n".join(L) + "\n"


def cell(v):
    if v is None:
        return "—"
    return "`" + short(v).replace("|", "\\|").replace("`", "'") + "`"


def cells(a, b):
    """Deux cellules ; pour deux listes de valeurs simples, seulement ce qui diffère."""
    simple = (str, int, float, bool)
    if isinstance(a, list) and isinstance(b, list) and all(isinstance(x, simple) for x in a + b):
        only_a, only_b = [x for x in a if x not in b], [x for x in b if x not in a]
        if only_a or only_b:
            return (cell("−" + ", −".join(map(str, only_a))) if only_a else "—",
                    cell("+" + ", +".join(map(str, only_b))) if only_b else "—")
    return cell(a), cell(b)


# ─── Programme ───────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--override", action="append", default=[], metavar="BRANCHE=REF",
                    help=f"lire BRANCHE à REF (sha, branche, ou {WORKTREE} = arbre de travail)")
    ap.add_argument("--json", help="écrire aussi le résultat en JSON")
    ap.add_argument("--only", action="append", default=[], help="ne comparer que ce composant (prod)")
    ap.add_argument("--baseline", help="JSON d'une exécution de référence : signale les écarts ajoutés/résolus")
    args = ap.parse_args()
    overrides = dict(o.split("=", 1) for o in args.override)

    rules = Rules(RULES)
    with tempfile.TemporaryDirectory(prefix="env-drift-") as tmp:
        # tree : chaque environnement à la révision qu'il suit aujourd'hui.
        # tree_next : `main` lu comme `develop`, c.-à-d. la prod après promotion.
        tree = Trees(overrides, tmp)
        dev = overrides.get("develop") or tree.resolve("develop")[1]
        tree_next = Trees(dict(overrides, main=dev), tmp, tree.cache, tree.notes)
        trees = {"preprod": tree, "prod": tree_next}
        apps = {env: load_apps(trees[env], env) for env in ENVS}
        apps_prod_now = load_apps(tree, "prod")
        pairs = dict(rules.pairs)
        common, only = [], {"preprod": [], "prod": []}
        declared_only = {"preprod": {}, "prod": {}}
        prod_names = set(apps["prod"])
        matched_prod = set()
        for name in sorted(apps["preprod"]):
            target = pairs.get(name, name)
            if target in prod_names:
                common.append((name, target))
                matched_prod.add(target)
            elif name in rules.only["preprod"]:
                declared_only["preprod"][name] = rules.only["preprod"][name]
            else:
                only["preprod"].append(name)
        for name in sorted(prod_names - matched_prod):
            if name in rules.only["prod"]:
                declared_only["prod"][name] = rules.only["prod"][name]
            else:
                only["prod"].append(name)

        result = {"apps": {}, "only": only, "declared_only": declared_only}
        for pre, prod in common:
            if args.only and prod not in args.only:
                continue
            try:
                result["apps"][prod] = compare(pre, prod, apps, rules, trees, tmp)
            except Error as e:
                result["apps"][prod] = {"error": str(e)}
        promotion = pending_promotion(tree)
        promo = {"apps": {}, "errors": {}, "back": git_log(tree, "develop", "main")}
        for name in sorted(set(apps_prod_now) | set(apps["prod"])):
            if args.only and name not in args.only:
                continue
            try:
                diff = promotion_diff(name, apps_prod_now, apps["prod"], tree, tree_next, tmp)
            except Error as e:
                promo["errors"][name] = str(e)
                continue
            if diff:
                promo["apps"][name] = diff
        baseline = None
        if args.baseline:
            with open(args.baseline) as f:
                baseline = json.load(f)
        sys.stdout.write(markdown(result, tree.notes, promotion, promo, baseline))

    bad = any(r.get("undeclared") or r.get("error") for r in result["apps"].values())
    if args.json:
        todo = sum(len(r.get("todo", [])) for r in result["apps"].values())
        with open(args.json, "w") as f:
            json.dump({"undeclared": flat_undeclared(result),
                       "errors": sorted(a for a, r in result["apps"].items() if r.get("error")),
                       "only": only, "todo": todo, "promotion": len(promotion),
                       "promotion_changes": sum(len(v) for v in promo["apps"].values()),
                       # Rien en attente : ni écart, ni todo, ni composant manquant, ni promotion.
                       "clean": not bad and not todo and not only["preprod"] and not only["prod"]
                                and not promotion and not promo["apps"] and not promo["back"]},
                      f, indent=1)
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Error as e:
        print(f"env-drift : {e}", file=sys.stderr)
        sys.exit(2)
