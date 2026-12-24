"""Mermaid, Markdown and JSON output."""
from __future__ import annotations

import json
import posixpath
import re
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from .model import MODULE, Graph
from .walk import SubGraph

ARROWS = {"resolved": "-->", "callback": "-.->|registers|", "guessed": "-.->|?|", "ambiguous": "-.->|??|", "unresolved": "-.->", "external": "-.->"}


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "#quot;")


def _label(node: str, graph: Graph) -> tuple[str, str | None]:
    """(label, file or None for synthetic leaves)."""
    if node.startswith("ext::"):
        return f"ext: {_esc(node[5:])}", None
    if node.startswith("?::"):
        return f"? {_esc(node[3:])}", None
    path, _, name = node.partition("::")
    d = graph.defs.get(node)
    if name == MODULE:
        return f"{_esc(posixpath.basename(path))}<br/><small>module</small>", path
    where = f"{path}:{d.line}" if d else path
    return f"{_esc(name)}<br/><small>{_esc(where)}</small>", path


def to_mermaid(sub: SubGraph, graph: Graph, group: Literal["file", "dir"] = "file") -> str:
    ids = {n: f"n{i}" for i, n in enumerate(sub.nodes)}
    groups: dict[str, list[str]] = {}
    loose: list[str] = []
    lines = ["flowchart LR"]
    for n in sub.nodes:
        label, path = _label(n, graph)
        line = f'{ids[n]}["{label}"]' + (":::faint" if path is None else "")
        if path is None:
            loose.append(line)
        else:
            key = path if group == "file" else (posixpath.dirname(path) or ".")
            groups.setdefault(key, []).append(line)
    for gi, (key, members) in enumerate(groups.items()):
        lines.append(f'  subgraph g{gi}["{_esc(key)}"]')
        lines += [f"    {m}" for m in members]
        lines.append("  end")
    lines += [f"  {m}" for m in loose]
    for e in sub.edges:
        lines.append(f"  {ids[e.src]} {ARROWS[e.kind]} {ids[e.dst]}")
    for ti, (n, count) in enumerate(sub.truncated.items()):
        lines.append(f'  t{ti}["+{count} more"]:::faint')
        lines.append(f"  {ids[n]} -.- t{ti}")
    lines.append("  classDef faint fill:#eee,stroke:#bbb,color:#777")
    return "\n".join(lines) + "\n"


def slug(entry: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", entry).strip("_")


MANIFEST = ".calltree-manifest"


def _anchor(heading: str) -> str:
    """GitHub-style anchor for a Markdown heading."""
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def _clean_previous(out: Path) -> None:
    """Delete the files the last run listed in the manifest, never anything outside out."""
    out = Path(out)
    manifest = out / MANIFEST
    if not manifest.is_file():
        return
    root = out.resolve()
    for name in manifest.read_text(encoding="utf-8").splitlines():
        if not name.strip():
            continue
        p = out / name
        if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(root):
            continue
        p.unlink()
    _prune_empty(out / "kb")


def _is_link(p: Path) -> bool:
    return p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction())


def _prune_empty(d: Path) -> None:
    """Remove empty folders under d, bottom-up, never entering a symlink or junction."""
    if _is_link(d) or not d.is_dir():
        return
    for child in d.iterdir():
        if child.is_dir() and not _is_link(child):
            _prune_empty(child)
    if not any(d.iterdir()):
        d.rmdir()


def write_outputs(subs: list[SubGraph], graph: Graph, out: Path, group: Literal["file", "dir"],
                  as_json: bool, kb_repo: str | None = None) -> list[Path]:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / MANIFEST
    _clean_previous(out)
    written = []
    used: set[str] = set()
    md = ["# Call tree", "", "Edges: solid = resolved, `?` = guessed by name, `??` = ambiguous, grey = unresolved or library.", ""]
    md += ["| Entry point | Functions | Cut off |", "|---|---:|---:|"]
    md += [f"| [`{sub.entry}`](#{_anchor(sub.entry)}) | {len(sub.nodes)} | {sum(sub.truncated.values())} |" for sub in subs]
    md.append("")
    for sub in subs:
        text = to_mermaid(sub, graph, group)
        name, n = slug(sub.entry), 2
        while name in used:
            name, n = f"{slug(sub.entry)}_{n}", n + 1
        used.add(name)
        p = out / f"{name}.mmd"
        p.write_text(text, encoding="utf-8")
        written.append(p)
        md += [f"## `{sub.entry}`", "", f"{len(sub.nodes)} functions, {len(sub.edges)} calls"
               + (f", {sum(sub.truncated.values())} cut off by limits" if sub.truncated else ""), "",
               "```mermaid", text.rstrip("\n"), "```", ""]
    p = out / "CALLTREE.md"
    p.write_text("\n".join(md), encoding="utf-8")
    written.append(p)
    if as_json:
        p = out / "graph.json"
        p.write_text(json.dumps({"defs": [asdict(d) for d in graph.defs.values()],
                                 "edges": [asdict(e) for e in graph.edges]}, indent=1), encoding="utf-8")
        written.append(p)
    if kb_repo is not None:
        from .kb import write_kb
        written += write_kb(graph, out, kb_repo, [s.entry for s in subs])
    manifest.write_text("\n".join(w.relative_to(out).as_posix() for w in written) + "\n", encoding="utf-8")
    return written
