"""Turn call sites into typed edges (resolved / guessed / ambiguous / unresolved / external)."""
from __future__ import annotations

import json
import posixpath
import re
from collections import defaultdict
from pathlib import Path

from .model import MODULE, CallSite, Definition, Edge, FileFacts, Graph, Import, def_id

CTOR_NAMES = ("__init__", "constructor")
TS_EXTS = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", "/index.ts", "/index.tsx", "/index.js", "/index.jsx")
RANK = {"resolved": 0, "callback": 0.5, "guessed": 1, "ambiguous": 2, "unresolved": 3, "external": 4}
SELF_REFS = {"this", "self", "cls"}
CONSTRUCTORS = {"__init__", "constructor"}
MAX_AMBIGUOUS = 3
MAX_HOPS = 4
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec|testdata)/|(^|/)test_[^/]*\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$")
# Methods nearly every library type has: a name match says nothing about which one is called.
NO_GUESS = {
    "go": {"Error", "String", "Close", "Read", "Write", "Len", "Less", "Swap", "Unwrap", "ServeHTTP",
           "MarshalJSON", "UnmarshalJSON", "Format", "Is", "As"},
    "es": {"toString", "valueOf", "toJSON", "then", "catch", "finally"},
    "python": {"close", "read", "write", "__enter__", "__exit__", "__str__", "__repr__"},
}
GO_BUILTIN_TYPES = {"string", "bool", "byte", "rune", "error", "any", "int", "int8", "int16", "int32", "int64",
                    "uint", "uint8", "uint16", "uint32", "uint64", "uintptr", "float32", "float64",
                    "complex64", "complex128"}
FAMILY = {"python": "python", "go": "go", "typescript": "es", "tsx": "es", "javascript": "es"}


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
        self.go_dirs: dict[str, list[str]] = defaultdict(list)  # dir -> go files
        for p in sorted(self.files):
            if self.files[p].lang == "go":
                self.go_dirs[posixpath.dirname(p)].append(p)
        self._pkg_cache: dict[str, list[str]] = {}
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
        return self.go_dirs.get(pkg_dir, [])

    # ---------- symbol lookup ----------
    def _same_package(self, src: str) -> list[str]:
        f = self.files[src]
        if f.lang != "go":
            return [src]
        if src not in self._pkg_cache:
            same = [p for p in self.go_dirs[posixpath.dirname(src)] if p != src and self.files[p].package == f.package]
            self._pkg_cache[src] = [src] + same
        return self._pkg_cache[src]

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
        if hops >= MAX_HOPS:
            return "none", None
        if imp is None:
            for star in (i for i in self.imports[file].values() if i.name == "*"):  # export * from "x"
                for t in self.module_files(file, star.module):
                    kind, val = self.find_symbol(t, name, hops + 1)
                    if kind in ("def", "class"):
                        return kind, val
            return "none", None
        targets = self.module_files(file, imp.module)
        if not targets:
            if imp.module.startswith("."):
                return "none", None  # relative import we could not place: never call it a library
            return "external", _external_package(imp.module, self.files[file].lang)
        if imp.name is None:
            return "none", None  # whole-module import used as a value
        for t in targets:
            # a default import is whatever the target exports as default, never the importing name
            w = (self.files[t].default_export or "default") if imp.name == "default" and t in self.files else imp.name
            kind, val = self.find_symbol(t, w, hops + 1)
            if kind in ("def", "class"):
                return kind, val
        return "none", None

    def find_method(self, file: str, cls: str, name: str, depth: int = 0) -> Definition | None:
        for f in self._same_package(file):  # Go: methods may live in any file of the package
            m = self.methods.get((f, cls), {}).get(name)
            if m is not None:
                return m
        if depth >= MAX_HOPS:
            return None
        for base in self.files[file].bases.get(cls, []):
            kind, val = self.find_symbol(file, base.split(".")[-1])
            if kind == "class":
                bfile, bcls = val.split("|", 1)
                found = self.find_method(bfile, bcls, name, depth + 1)
                if found is not None:
                    return found
        return None

    def find_nested(self, caller_id: str, name: str) -> Definition | None:
        """A function defined inside the caller or one of its enclosing functions."""
        path, _, qual = caller_id.partition("::")
        caller = self.defs.get(caller_id)
        parts = qual.split(".")
        for i in range(len(parts), 0, -1):
            if caller is not None and caller.cls and i == 1:
                break  # do not treat sibling methods as nested functions
            d = self.defs.get(f"{path}::{'.'.join(parts[:i])}.{name}")
            if d is not None and d.cls is None:
                return d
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
        if kind == "defref":
            return [Edge(src, call.name, "callback")] if call.name in self.defs else []
        if kind == "load":  # static import: only repo modules matter (build_graph keeps the ones that run code)
            hits = self.module_files(file, call.name)
            return [Edge(src, def_id(hits[0], MODULE), "resolved")] if hits and hits[0] != file else []
        if kind == "callback":
            recv = call.receiver
            as_call = CallSite(call.caller, call.name, None if recv in SELF_REFS else recv,
                               "self" if recv in SELF_REFS else "plain" if recv is None else "member", call.line)
            return [Edge(src, e.dst, "callback") for e in self.resolve(file, as_call)
                    if e.kind == "resolved" and e.dst in self.defs
                    and self.defs[e.dst].name not in CONSTRUCTORS and self.defs[e.dst].name != MODULE]
        if kind == "import":
            hits = self._ts_module(file, call.name)
            if hits and call.receiver:  # import("x").then(m => m.Name)
                for t in hits:
                    k, val = self.find_symbol(t, call.receiver)
                    if k == "def":
                        return [Edge(src, val.id, "resolved")]
            if hits:
                return [Edge(src, def_id(hits[0], MODULE), "resolved")]
            if call.name.startswith("."):
                return []
            return [Edge(src, f"ext::{_external_package(call.name, self.files[file].lang)}", "external")]
        if kind == "member" and self.files[file].receivers.get(src) == call.receiver:
            kind = "self"
        if kind == "self" and caller is not None and caller.cls:
            m = self.find_method(file, caller.cls, call.name)
            if m is not None:
                return [Edge(src, m.id, "resolved")]
            return self.by_name_edges(src, call.name)
        if kind == "plain":
            nested = self.find_nested(src, call.name)
            if nested is not None:
                return [Edge(src, nested.id, "resolved")]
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
        receiver = (call.receiver or "").strip()
        lang = self.files[file].lang
        m_new = re.match(r"new\s+([\w$]+)\s*\(", receiver)
        if m_new:  # new X().name()
            k, val = self.find_symbol(file, m_new.group(1))
            if k == "class":
                f, cls = val.split("|", 1)
                m = self.find_method(f, cls, call.name)
                return [Edge(src, m.id, "resolved")] if m else []
            return [Edge(src, f"ext::{val}", "external")] if k == "external" else []
        m_head = re.match(r"[\w$]+", receiver)
        head = m_head.group(0) if m_head else ""
        chained = "(" in receiver or "[" in receiver
        if lang == "go" and not chained and head in self.files[file].var_types.get(src, {}):
            typed = self.go_typed_call(file, src, receiver, call.name)
            if typed is not None:
                return typed
        imp = self.imports[file].get(head)
        if imp is not None and imp.name is not None and lang == "python":
            sep = "" if imp.module.endswith(".") else "."
            sub_targets = self.module_files(file, f"{imp.module}{sep}{imp.name}")  # from pkg import module
            if sub_targets:
                imp = Import(file, head, f"{imp.module}{sep}{imp.name}", None)
        if imp is not None:
            if imp.name is None:  # module import: mod.f() / pkg.sub.f()
                rest = receiver[len(head):].lstrip(".") if not chained else ""
                if lang == "python":
                    spec = (receiver if imp.module.split(".")[0] == head else
                            imp.module + ("." + rest if rest else "")) if not chained else imp.module
                else:
                    spec = imp.module + ("/" + rest.replace(".", "/") if rest else "")
                targets = self.module_files(file, spec) or self.module_files(file, imp.module)
                if not targets:
                    if imp.module.startswith("."):
                        return []
                    return [Edge(src, f"ext::{_external_package(imp.module, lang)}", "external")]
                if chained:
                    return []  # mod.make().run(): result type unknown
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
            if k == "class" and not chained:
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
        if chained:
            return []  # a.b().c(): no type for the chain, guessing by name is mostly wrong
        return self.by_name_edges(src, call.name)

    # ---------- Go types ----------
    def _go_type(self, ctx: str, typ: str) -> tuple:
        """("repo", package files, Name) | ("external", package) | ("builtin",) for a type seen from ctx."""
        if "." in typ:
            alias, name = typ.split(".", 1)
            imp = self.imports[ctx].get(alias)
            if imp is None:
                return ("unknown",)
            files = self.module_files(ctx, imp.module)
            return ("repo", files, name) if files else ("external", _external_package(imp.module, "go"))
        if typ in GO_BUILTIN_TYPES or typ == "[]":
            return ("builtin",)
        return ("repo", self._same_package(ctx), typ)

    def go_typed_call(self, file: str, src: str, receiver: str, method: str) -> list[Edge] | None:
        """Edges for recv.a.b.method() when the types along the way are known, else None (fall back)."""
        parts = receiver.split(".")
        ctx, typ = file, self.files[file].var_types[src][parts[0]]
        if typ == "?":
            return None  # declared more than once with different types: fall back
        for seg in parts[1:]:  # walk struct fields
            t = self._go_type(ctx, typ)
            if t[0] == "external":
                return [Edge(src, f"ext::{t[1]}", "external")]
            if t[0] == "builtin":
                return []
            if t[0] != "repo":
                return None
            owner = next((f for f in t[1] if t[2] in self.files[f].field_types), None)
            if owner is None or seg not in self.files[owner].field_types[t[2]]:
                return None
            ctx, typ = owner, self.files[owner].field_types[t[2]][seg]
        t = self._go_type(ctx, typ)
        if t[0] == "external":
            return [Edge(src, f"ext::{t[1]}", "external")]
        if t[0] == "builtin":
            return []
        if t[0] != "repo" or not t[1]:
            return None
        if any(t[2] in self.files[f].interfaces for f in t[1]):
            return None  # interface: any implementation may run, so guess by name
        m = self.find_method(t[1][0], t[2], method)
        return [Edge(src, m.id, "resolved")] if m is not None else None

    def by_name_edges(self, src: str, name: str) -> list[Edge]:
        fam = FAMILY.get(self.files[src.split("::", 1)[0]].lang) if src.split("::", 1)[0] in self.files else None
        if name in NO_GUESS.get(fam, ()):
            return []
        # obj.name() can only reach a method: plain and nested functions are never candidates
        cands = [d for d in self.by_name.get(name, []) if d.cls and d.id != src and FAMILY.get(d.lang) == fam]
        if not TEST_PATH.search(src.split("::", 1)[0]):
            cands = [d for d in cands if not TEST_PATH.search(d.file)]  # app code never calls test fakes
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
    loads: list[Edge] = []
    for f in facts:
        for call in f.calls:
            for e in r.resolve(f.path, call):
                if call.kind == "load":
                    loads.append(e)
                    continue
                key = (e.src, e.dst)
                if key not in best or RANK[e.kind] < RANK[best[key].kind]:
                    best[key] = e
    # Importing a module runs its top-level code. Link to it only when that code reaches repo code:
    # it calls or registers a repo function, or imports a module that does. (Library-only setup
    # such as `const styles = cva(...)` is left out: it would link every importer to it.)
    runs = {e.src for e in best.values() if e.kind != "external"}
    grew = True
    while grew:
        grew = False
        for e in loads:
            if e.dst in runs and e.src not in runs:
                runs.add(e.src)
                grew = True
    for e in loads:
        if e.dst in runs and (e.src, e.dst) not in best:
            best[(e.src, e.dst)] = e
    return Graph(defs=r.defs, edges=list(best.values()), files=r.files)
