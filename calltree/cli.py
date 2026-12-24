"""calltree <repo>: Mermaid call graphs from the repo's entry points."""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from .entry import find_entries
from .lang import load_facts
from .render import write_outputs
from .resolve import build_graph
from .walk import walk

LANG_FLAGS = {"py": {"python"}, "ts": {"typescript", "tsx", "javascript"}, "js": {"javascript"}, "go": {"go"}}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="calltree", description=__doc__)
    p.add_argument("repo", type=Path)
    p.add_argument("--entry", action="append", default=[], metavar="FILE:FUNC",
                   help="start point (repeatable); replaces auto-detection")
    p.add_argument("--depth", type=int, default=6)
    p.add_argument("--max-nodes", type=int, default=80)
    p.add_argument("--lang", default=None, help="comma list of py,ts,js,go (default: all)")
    p.add_argument("--show-external", action="store_true", help="draw library calls")
    p.add_argument("--group", choices=["file", "dir"], default="file")
    p.add_argument("--out", type=Path, default=Path("calltree-out"))
    p.add_argument("--json", action="store_true", help="also write graph.json")
    p.add_argument("--kb", action="store_true", help="also write kb/: one markdown page per source file")
    p.add_argument("--repo-name", default=None, help="repo name on --kb pages (default: the folder name)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    repo: Path = args.repo
    if not repo.is_dir():
        print(f"calltree: {repo} is not a directory", file=sys.stderr)
        return 2
    langs = None
    if args.lang:
        langs = set()
        for flag in args.lang.split(","):
            if flag.strip() not in LANG_FLAGS:
                print(f"calltree: unknown language {flag!r} (use py,ts,js,go)", file=sys.stderr)
                return 2
            langs |= LANG_FLAGS[flag.strip()]

    facts = load_facts(repo, langs)
    graph = build_graph(facts, repo)
    entries, warnings = find_entries(graph, repo, args.entry)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    if args.entry and not entries:
        print("calltree: none of the --entry points were found", file=sys.stderr)
        return 1
    subs = [walk(graph, e, args.depth, args.max_nodes, args.show_external) for e in entries]
    kb_repo = (args.repo_name or repo.resolve().name) if args.kb else None
    paths = write_outputs(subs, graph, args.out, args.group, args.json, kb_repo)

    kinds = Counter(e.kind for e in graph.edges)
    print(f"files parsed: {len(facts)}")
    print(f"files with errors: {sum(f.errors for f in facts)}")
    print(f"functions: {len(graph.defs)}")
    print("edges: " + ", ".join(f"{k}: {kinds.get(k, 0)}"
                                for k in ("resolved", "callback", "guessed", "ambiguous", "unresolved", "external")))
    print(f"entry points: {len(entries)}")
    for sub in subs:
        cut = sum(sub.truncated.values())
        print(f"  {sub.entry}: {len(sub.nodes)} functions" + (f", {cut} cut off" if cut else ""))
    print(f"output: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
