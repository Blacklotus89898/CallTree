"""Turn call sites into typed edges (resolved / guessed / ambiguous / unresolved / external)."""
from __future__ import annotations

import json
import posixpath
import re
from collections import defaultdict
from pathlib import Path

from .model import MODULE, CallSite, Definition, Edge, FileFacts, Graph, Import

CTOR_NAMES = ("__init__", "constructor")
TS_EXTS = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", "/index.ts", "/index.tsx", "/index.js", "/index.jsx")
RANK = {"resolved": 0, "guessed": 1, "ambiguous": 2, "unresolved": 3, "external": 4}
MAX_AMBIGUOUS = 3
MAX_HOPS = 4


def _external_package(spec: str, lang: str) -> str:
    spec = spec.removeprefix("node:")
    if lang == "python":
        return spec.lstrip(".").split(".")[0] or spec
    parts = spec.split("/")
    if lang == "go":
        return "/".join(parts[:3]) if "." in parts[0] else parts[0]
    return "/".join(parts[:2]) if spec.startswith("@") else parts[0]


def _load_json_lenient(path: Path) -> dict:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
        # drop // and /* */ comments, but never inside strings ("@/*", "**/*.ts")
        raw = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", raw, flags=re.S)
        raw = re.sub(r'("(?:\\.|[^"\\])*")|,(\s*[}\]])', lambda m: m.group(1) or m.group(2), raw)
        return json.loads(raw)
    except (OSError, ValueError):
        return {}


class Resolver:
    def __init__(self, facts: list[FileFacts], repo: Path):
        self.repo = Path(repo)
        self.files = {f.path: f for f in facts}
        self.defs: dict[str, Definition] = {d.id: d for f in facts for d in f.defs}
        self.top: dict[str, dict[str, Definition]] = defaultdict(dict)  # file -> name -> top-level def
        self.methods: dict[tuple[str, str], dict[str, Definition]] = defaultdict(dict)
        self.classes: dict[str, set[str]] = defaultdict(set)
        self.by_name: dict[str, list[Definition]] = defaultdict(list)
        self.imports: dict[str, dict[str, Import]] = defaultdict(dict)
        for f in facts:
            self.classes[f.path].update(f.bases)
            for d in f.defs:
                self.by_name[d.name].append(d)
                if d.cls:
                    self.methods[(f.path, d.cls)][d.name] = d
                    self.classes[f.path].add(d.cls)
                elif "." not in d.id.split("::", 1)[1]:
                    self.top[f.path][d.name] = d
            for imp in f.imports:
                self.imports[f.path][imp.local] = imp
        self._tsconfig_cache: dict[str, tuple[str, dict, str | None]] = {}
        self._gomod_cache: dict[str, tuple[str, str] | None] = {}

    # ---------- module lookup ----------
    def module_files(self, src: str, spec: str) -> list[str]:
        lang = self.files[src].lang
        if lang == "python":
            return self._py_module(src, spec)
        if lang == "go":
            return self._go_package(src, spec)
        return self._ts_module(src, spec)

    def _first_existing(self, candidates) -> list[str]:
        for c in candidates:
            c = posixpath.normpath(c)
            if c in self.files:
                return [c]
        return []

    def _py_module(self, src: str, spec: str) -> list[str]:
        dots = len(spec) - len(spec.lstrip("."))
        rest = spec[dots:].replace(".", "/")
        if dots:
            base = posixpath.dirname(src)
            for _ in range(dots - 1):
                base = posixpath.dirname(base)
            bases = [base]
        else:
            bases = ["", "src"] + [posixpath.dirname(src)]
        cands = []
        for b in bases:
            p = posixpath.join(b, rest) if rest else b
            cands += [f"{p}.py", f"{p}/__init__.py"]
        return self._first_existing(c.lstrip("/") for c in cands)

    def _nearest(self, src: str, filename: str) -> str | None:
        d = posixpath.dirname(src)
        while True:
            if (self.repo / d / filename).is_file():
                return d
            if not d:
                return None
            d = posixpath.dirname(d)

    def _tsconfig(self, src: str) -> tuple[str, dict, str | None]:
        d = self._nearest(src, "tsconfig.json")
        if d is None:
            return "", {}, None
        if d not in self._tsconfig_cache:
            opts = _load_json_lenient(self.repo / d / "tsconfig.json").get("compilerOptions", {})
            base_url = opts.get("baseUrl")
            base = posixpath.normpath(posixpath.join(d, base_url)) if base_url else d
            self._tsconfig_cache[d] = (base if base != "." else "", opts.get("paths", {}) or {}, base_url)
        return self._tsconfig_cache[d]

    def _ts_module(self, src: str, spec: str) -> list[str]:
        if spec.startswith("."):
            roots = [posixpath.join(posixpath.dirname(src), spec)]
        else:
            base, paths, base_url = self._tsconfig(src)
            roots = []
            for pattern, targets in paths.items():
                prefix = pattern.rstrip("*")
                if (pattern.endswith("*") and spec.startswith(prefix)) or spec == pattern:
                    tail = spec[len(prefix):] if pattern.endswith("*") else ""
                    roots += [posixpath.join(base, t.replace("*", tail)) for t in targets]
            if base_url is not None:
                roots.append(posixpath.join(base, spec))
        cands = []
        for r in roots:
            stem = re.sub(r"\.(js|jsx|mjs)$", "", r)
            cands += [r + e for e in TS_EXTS] + [stem + e for e in TS_EXTS[1:]]
        return self._first_existing(c.lstrip("/") for c in cands)

    def _go_package(self, src: str, spec: str) -> list[str]:
        d = self._nearest(src, "go.mod")
        if d is None:
            return []
        if d not in self._gomod_cache:
            m = re.search(r"^module\s+(\S+)", (self.repo / d / "go.mod").read_text(errors="replace"), re.M)
            self._gomod_cache[d] = (d, m.group(1)) if m else None
        info = self._gomod_cache[d]
        if not info or not (spec == info[1] or spec.startswith(info[1] + "/")):
            return []
        pkg_dir = posixpath.normpath(posixpath.join(info[0], spec[len(info[1]):].lstrip("/")))
        pkg_dir = "" if pkg_dir == "." else pkg_dir
        return sorted(p for p in self.files if posixpath.dirname(p) == pkg_dir and p.endswith(".go"))

    # ---------- symbol lookup ----------
    def _same_package(self, src: str) -> list[str]:
        f = self.files[src]
        if f.lang != "go":
            return [src]
        d = posixpath.dirname(src)
        return [src] + sorted(p for p, ff in self.files.items()
                              if p != src and ff.lang == "go" and posixpath.dirname(p) == d and ff.package == f.package)

    def find_symbol(self, file: str, name: str, hops: int = 0) -> tuple[str, Definition | str | None]:
        """Look `name` up as seen from `file`.

        Returns ("def", Definition) | ("class", "<file>|<Class>") | ("external", package) | ("none", None).
        """
        for f in self._same_package(file):
            if name in self.top[f]:
                return "def", self.top[f][name]
            if name in self.classes[f]:
                return "class", f"{f}|{name}"
        imp = self.imports[file].get(name)
        if imp is None or hops >= MAX_HOPS:
            return "none", None
        targets = self.module_files(file, imp.module)
        if not targets:
            return "external", _external_package(imp.module, self.files[file].lang)
        if imp.name is None:
            return "none", None  # whole-module import used as a value
        wanted = [imp.name] if imp.name != "default" else [name, "default"]
        for t in targets:
            for w in wanted:
                kind, val = self.find_symbol(t, w, hops + 1)
                if kind in ("def", "class"):
                    return kind, val
        if imp.name == "default" and targets and len(self.top[targets[0]]) == 1:
            return "def", next(iter(self.top[targets[0]].values()))
        return "none", None

    def find_method(self, file: str, cls: str, name: str, depth: int = 0) -> Definition | None:
        m = self.methods.get((file, cls), {}).get(name)
        if m is not None or depth >= MAX_HOPS:
            return m
        for base in self.files[file].bases.get(cls, []):
            kind, val = self.find_symbol(file, base.split(".")[-1])
            if kind == "class":
                bfile, bcls = val.split("|", 1)
                found = self.find_method(bfile, bcls, name, depth + 1)
                if found is not None:
                    return found
        return None

    def constructor(self, class_ref: str) -> Definition | None:
        f, cls = class_ref.split("|", 1)
        for n in CTOR_NAMES:
            m = self.find_method(f, cls, n)
            if m is not None:
                return m
        return None

    # ---------- per call ----------
    def resolve(self, file: str, call: CallSite) -> list[Edge]:
        src = call.caller
        caller = self.defs.get(src)
        kind = call.kind
        if kind == "member" and self.files[file].receivers.get(src) == call.receiver:
            kind = "self"
        if kind == "self" and caller is not None and caller.cls:
            m = self.find_method(file, caller.cls, call.name)
            if m is not None:
                return [Edge(src, m.id, "resolved")]
            return self.by_name_edges(src, call.name)
        if kind == "plain":
            k, val = self.find_symbol(file, call.name)
            if k == "def":
                return [Edge(src, val.id, "resolved")]
            if k == "class":
                ctor = self.constructor(val)
                return [Edge(src, ctor.id, "resolved")] if ctor else []
            if k == "external":
                return [Edge(src, f"ext::{val}", "external")]
            return []  # builtin or global: no edge
        # member call obj.name()
        receiver = call.receiver or ""
        head = receiver.split(".")[0]
        imp = self.imports[file].get(head) if re.fullmatch(r"[\w$.]+", receiver) else None
        if imp is not None:
            lang = self.files[file].lang
            if imp.name is None:  # module import: mod.f() / pkg.sub.f()
                rest = receiver[len(head):].lstrip(".")
                spec = imp.module + (("." if lang == "python" else "/") + rest.replace(".", "/" if lang != "python" else ".") if rest else "")
                targets = self.module_files(file, spec) or (self.module_files(file, imp.module) if rest else [])
                if not targets:
                    return [Edge(src, f"ext::{_external_package(imp.module, lang)}", "external")]
                for t in targets:
                    k, val = self.find_symbol(t, call.name, 1)
                    if k == "def":
                        return [Edge(src, val.id, "resolved")]
                    if k == "class":
                        ctor = self.constructor(val)
                        return [Edge(src, ctor.id, "resolved")] if ctor else []
                return self.by_name_edges(src, call.name)
            k, val = self.find_symbol(file, head)  # from x import Thing; Thing.method()
            if k == "external":
                return [Edge(src, f"ext::{val}", "external")]
            if k == "class":
                f, cls = val.split("|", 1)
                m = self.find_method(f, cls, call.name)
                if m is not None:
                    return [Edge(src, m.id, "resolved")]
        elif head and head == receiver:
            k, val = self.find_symbol(file, head)
            if k == "class":  # static call on a local class
                f, cls = val.split("|", 1)
                m = self.find_method(f, cls, call.name)
                if m is not None:
                    return [Edge(src, m.id, "resolved")]
        return self.by_name_edges(src, call.name)

    def by_name_edges(self, src: str, name: str) -> list[Edge]:
        cands = [d for d in self.by_name.get(name, []) if d.id != src]
        if not cands:
            return []  # library method on an unknown object
        if len(cands) == 1:
            return [Edge(src, cands[0].id, "guessed")]
        if len(cands) <= MAX_AMBIGUOUS:
            return [Edge(src, d.id, "ambiguous") for d in sorted(cands, key=lambda d: d.id)]
        return [Edge(src, f"?::{name}", "unresolved")]


def build_graph(facts: list[FileFacts], repo: Path) -> Graph:
    r = Resolver(facts, repo)
    best: dict[tuple[str, str], Edge] = {}
    for f in facts:
        for call in f.calls:
            for e in r.resolve(f.path, call):
                key = (e.src, e.dst)
                if key not in best or RANK[e.kind] < RANK[best[key].kind]:
                    best[key] = e
    return Graph(defs=r.defs, edges=list(best.values()), files=r.files)
