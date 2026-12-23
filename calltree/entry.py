"""Entry point detection per language, plus explicit --entry and a fallback ranking."""
from __future__ import annotations

import json
import re
import tomllib
from collections import Counter
from pathlib import Path

from .model import MODULE, Graph, def_id

PY_MAIN_FILES = {"main.py", "app.py", "manage.py", "__main__.py"}
NEXT_PAGE = re.compile(r"(^|/)(src/)?(app/(.*/)?(page|layout)|pages/.*)\.(tsx|jsx|ts|js)$")
NEXT_ROUTE = re.compile(r"(^|/)(src/)?app/(.*/)?route\.(ts|js)$")
HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
FALLBACK_COUNT = 5


def _module(path: str) -> str:
    return def_id(path, MODULE)


def _top_defs(graph: Graph, path: str):
    return [d for d in graph.files[path].defs if d.cls is None and "." not in d.id.split("::", 1)[1]]


def _python(graph: Graph, repo: Path) -> list[str]:
    found = [_module(p) for p, f in graph.files.items()
             if f.lang == "python" and (f.has_main_guard or p.rsplit("/", 1)[-1] in PY_MAIN_FILES)]
    pyproject = repo / "pyproject.toml"
    if pyproject.is_file():
        try:
            scripts = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {}).get("scripts", {})
        except (tomllib.TOMLDecodeError, OSError):
            scripts = {}
        for target in scripts.values():
            mod, _, func = str(target).partition(":")
            rel = mod.replace(".", "/")
            for cand in (f"{rel}.py", f"{rel}/__init__.py", f"src/{rel}.py", f"src/{rel}/__init__.py"):
                if cand in graph.files:
                    did = def_id(cand, func.split(".")[-1]) if func else _module(cand)
                    found.append(did)
                    break
    return found


def _ecmascript(graph: Graph, repo: Path) -> list[str]:
    found = []
    es = [p for p, f in graph.files.items() if f.lang in ("typescript", "tsx", "javascript")]
    pkg_dirs = sorted({"/".join(p.split("/")[:i]) for p in es for i in range(p.count("/") + 1)})
    for d in pkg_dirs:  # the root package and every workspace package
        pkg = repo / d / "package.json"
        if not pkg.is_file():
            continue
        try:
            data = json.loads(pkg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            continue
        targets = [data.get("main")]
        b = data.get("bin")
        targets += list(b.values()) if isinstance(b, dict) else [b]
        start = (data.get("scripts") or {}).get("start", "")
        targets += [tok for tok in str(start).split() if re.search(r"\.(m?[jt]sx?|cjs)$", tok)]
        prefix = f"{d}/" if d else ""
        hits = [prefix + t.removeprefix("./") for t in targets if isinstance(t, str)]
        hits = [h for h in hits if h in graph.files]
        if not hits and d:  # main points at built output: use the package's source index
            hits = next(([f"{prefix}src/index.{x}"] for x in ("ts", "tsx", "js", "jsx", "mjs")
                         if f"{prefix}src/index.{x}" in graph.files), [])
        found += [_module(h) for h in hits]
    for p, f in graph.files.items():
        if f.lang not in ("typescript", "tsx", "javascript"):
            continue
        if NEXT_ROUTE.search(p):
            found += [d.id for d in _top_defs(graph, p) if d.name in HTTP_METHODS]
        elif NEXT_PAGE.search(p):
            tops = _top_defs(graph, p)
            dflt = f.default_export
            main = next((d for d in tops if d.name == dflt), None) if dflt else next(
                (d for d in tops if d.name[:1].isupper()), None)  # default export not understood: best guess
            if main is not None:
                found.append(main.id)
        if any(c.caller == _module(p) and c.name == "listen" for c in f.calls):
            found.append(_module(p))
    return found


def _go(graph: Graph) -> list[str]:
    return [def_id(p, "main") for p, f in graph.files.items()
            if f.lang == "go" and f.package == "main" and def_id(p, "main") in graph.defs]


def _fallback(graph: Graph) -> list[str]:
    incoming = {e.dst for e in graph.edges}
    out = Counter(e.src for e in graph.edges)
    roots = [d for d in graph.defs if d not in incoming]
    roots.sort(key=lambda d: (-out[d], d))
    return roots[:FALLBACK_COUNT]


def parse_entry(spec: str, repo: Path) -> tuple[str, str]:
    """FILE[:FUNC] -> (repo-relative posix path, func or ""). Handles ./x, absolute and C:/ paths."""
    s = spec.replace("\\", "/")
    m = re.match(r"^(.*?)(?::([\w$.]+))?$", s)
    path, func = (m.group(1), m.group(2) or "") if m else (s, "")
    if re.match(r"^[A-Za-z]:/|^/", path):
        try:
            path = Path(path).resolve().relative_to(Path(repo).resolve()).as_posix()
        except ValueError:
            pass
    while path.startswith("./"):
        path = path[2:]
    return path, func


def find_entries(graph: Graph, repo: Path, explicit: list[str]) -> tuple[list[str], list[str]]:
    """Entry ids and warnings. Explicit FILE:FUNC entries replace auto-detection."""
    warnings: list[str] = []
    if explicit:
        found = []
        for spec in explicit:
            path, func = parse_entry(spec, Path(repo))
            did = def_id(path, func) if func else _module(path)
            if did in graph.defs or (not func and path in graph.files):
                found.append(did)
            elif func and path in graph.files and (m := [d for d in graph.defs if d.startswith(f"{path}::") and d.endswith(f".{func}")]):
                found.append(sorted(m)[0])
            else:
                warnings.append(f"entry {spec} not found")
        return found, warnings
    found = _python(graph, Path(repo)) + _ecmascript(graph, Path(repo)) + _go(graph)
    found = list(dict.fromkeys(found))
    if not found:
        found = _fallback(graph)
        warnings.append("no entry point detected; using functions nobody calls, ranked by how many calls they make")
    return found, warnings
