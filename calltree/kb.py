"""--kb: one search-ready markdown page per source file, for a knowledge base.

Pages are deterministic (sorted, no dates or commit IDs) so a re-run only
changes the pages whose calls changed. Unresolved edges are left out.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .model import MODULE, Definition, Edge, Graph
from .resolve import TEST_PATH

HEAD = "---\ngenerated_by: calltree\n---\n"
MAX_LIST = 50
MARK = {"resolved": "", "callback": " (registers)", "guessed": "?", "ambiguous": "??"}


def _title(d: Definition) -> str:
    return f"{d.cls}.{d.name}" if d.cls else d.name


def _where(node: str, graph: Graph) -> tuple[str, str, int]:
    """(label, path, line) for a def id or a "<path>::<module>" caller."""
    d = graph.defs.get(node)
    if d:
        return _title(d), d.file, d.line
    return "(module)", node.rsplit("::", 1)[0], 1


def _capped(items: list[str]) -> str:
    items = sorted(set(items))
    text = ", ".join(items[:MAX_LIST])
    return text + (f", … and {len(items) - MAX_LIST} more" if len(items) > MAX_LIST else "")


def _section(d: Definition, repo: str, graph: Graph, out_e: list[Edge], in_e: list[Edge]) -> list[str]:
    lines = [f"## {_title(d)}", f"{repo} · `{d.file}:{d.line}` · {d.lang}"]
    callers, tests = [], []
    for e in in_e:
        label, path, line = _where(e.src, graph)
        (tests if TEST_PATH.search(path) else callers).append(f"`{label}`{MARK[e.kind]} ({path}:{line})")
    calls, registers, guessed, ambiguous, libs = [], [], [], [], []
    for e in out_e:
        if e.kind == "external":
            libs.append(e.dst.split("::", 1)[1])
            continue
        callee = graph.defs[e.dst]
        here = "" if callee.file == d.file else f" ({callee.file}:{callee.line})"
        if e.kind == "resolved":
            calls.append(f"`{_title(callee)}`{here}")
        elif e.kind == "callback":
            registers.append(f"`{_title(callee)}`{here}")
        elif e.kind == "guessed":
            guessed.append(f"`{_title(callee)}`?{here}")
        else:
            ambiguous.append(f"`{e.dst}`??")
    for name, items in (("Called by", callers), ("Calls", calls), ("Registers", registers), ("Guessed", guessed),
                        ("Ambiguous", ambiguous), ("Tests", tests), ("Libraries", libs)):
        if items:
            lines.append(f"- {name}: {_capped(items) if name != 'Libraries' else ', '.join(sorted(set(items)))}")
    return lines


def write_kb(graph: Graph, out: Path, repo: str, entries: list[str]) -> list[Path]:
    kb = Path(out) / "kb"
    known = {"resolved", "callback", "guessed", "ambiguous", "external"}
    edges = sorted({e for e in graph.edges if e.kind in known
                    and (e.kind == "external" or e.dst in graph.defs)}, key=lambda e: (e.src, e.dst, e.kind))
    out_e: dict[str, list[Edge]] = defaultdict(list)
    in_e: dict[str, list[Edge]] = defaultdict(list)
    for e in edges:
        out_e[e.src].append(e)
        if e.kind != "external":
            in_e[e.dst].append(e)
    by_file: dict[str, list[Definition]] = defaultdict(list)
    for d in graph.defs.values():
        if d.name != MODULE:
            by_file[d.file].append(d)
    written = []
    for path in sorted(by_file):
        defs = sorted(by_file[path], key=lambda d: (d.line, _title(d)))
        md = [HEAD.rstrip("\n"), f"# {repo} · {path}", ""]
        for d in defs:
            md += _section(d, repo, graph, out_e[d.id], in_e[d.id]) + [""]
        p = kb / f"{path}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes("\n".join(md).rstrip("\n").encode("utf-8") + b"\n")
        written.append(p)
    index = [HEAD.rstrip("\n"), f"# {repo} · code map", ""]
    if entries:
        index += ["Entry points:", ""] + [f"- `{e}`" for e in sorted(entries)] + [""]
    index.append(f"{len(by_file)} files, {sum(len(v) for v in by_file.values())} functions, {len(edges)} calls")
    kb.mkdir(parents=True, exist_ok=True)
    p = kb / "INDEX.md"
    p.write_bytes(("\n".join(index) + "\n").encode("utf-8"))
    written.append(p)
    return written
