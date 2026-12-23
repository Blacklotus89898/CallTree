# CallTree — design

Date: 2026-12-23 · Status: draft for approval

## Intent

Point a CLI at any code repo; it finds the app's entry point(s) and writes a Mermaid graph of what calls what, starting there. A developer reading an unfamiliar repo can follow any call path from the start without opening every file. Same goal as the transcript viewer: see the structure, then load only what matters into context (human or Claude).

## Goals

- One command: `calltree <repo>` → Mermaid files (`.mmd`) plus a Markdown file that embeds them (renders on GitHub).
- Languages in v1: **Python, TypeScript/TSX/JavaScript, Go** (covers most of the user's repos). The design lets more languages be added by writing one query file each.
- Auto-detect entry points; allow `--entry file.py:main` to override or add.
- Readable output on real repos: each function appears once (a graph, not every path), depth limit, folding of library calls.
- Honest about guesses: calls it could not resolve, or resolved by name only, are drawn differently.

## Non-goals (v1)

- Type-accurate resolution (that is approach 2, a later "precise" mode).
- Runtime tracing.
- Interactive explorer (later, possibly inside the ConversationTree viewer).
- Java, C#, C/C++, Dart, GDScript (later, via new query files).

## Anti-goals

- A graph so big it is unreadable: worse than nothing. Hard caps beat completeness.
- Silent wrong edges presented as certain.
- Needing the repo to build or its dependencies installed.

## Approaches considered

1. **Parse source with tree-sitter, resolve by name and imports.** One engine for all languages, no project setup, fast; approximate on dynamic dispatch. **Picked** by the user.
2. Language servers' call hierarchy (Pyright, tsserver, gopls). Accurate, but each must be installed and the repo must be set up. Kept as a later optional mode.
3. Wrap code2flow / pyan / go-callvis. Fastest start, inconsistent output, big gaps (TSX, C#).

## Design

### Pipeline

1. **Scan**: walk the repo with `git ls-files` when it is a git repo (respects .gitignore), else a walk skipping `node_modules`, `.venv`, `vendor`, `dist`, `build`, `.git`. Pick files by extension.
2. **Parse**: tree-sitter per file (`tree-sitter-language-pack`). Per language, a query file (`queries/<lang>.scm`) captures: function/method definitions (with enclosing class), call sites (callee expression), imports. TS/JS also counts `const f = () => …` / `function` expressions bound to a name as definitions, and JSX elements with a capitalised name (`<Foo />`) as calls to `Foo`, so React trees show up.
3. **Symbol table**: every definition gets an id `path::Class.method` or `path::func`, with its line.
4. **Resolve** each call site, in order, first hit wins:
   1. `self.x()` / `this.x()` → method `x` in the enclosing class (then its base classes if found in the repo).
   2. Plain `x()` → definition in the same file, then a name imported into that file (follow relative imports and TS path aliases from `tsconfig.json`; Go: same package directory).
   3. `mod.x()` where `mod` is an imported module of the repo → `x` in that module.
   4. `obj.x()` with unknown `obj` → if exactly one repo definition is named `x`: edge marked **guessed**. If 2–3: edges to each, marked **ambiguous**. More: one **unresolved** leaf.
   5. Otherwise it is external (stdlib / library): folded into a per-package leaf (`ext: requests`), hidden by default.
5. **Entry points** (auto, all that match):
   - Python: `if __name__ == "__main__":` blocks, `[project.scripts]` in pyproject, `main.py`/`app.py`/`manage.py` module level.
   - TS/JS: `package.json` `main`/`bin`/`scripts.start` targets; Next.js `app/**/page.*`, `app/**/route.*`, `pages/**`; files calling `.listen(`.
   - Go: `func main()` in `package main`.
   - If none found: functions nobody calls, ranked by how many they call (top 5), with a warning.
6. **Walk**: breadth-first from each entry, depth limit (default 6), node cap (default 80 per diagram). Each function is drawn once; a call back to an already drawn node is an edge, not a copy; recursion and cycles show as edges back. Nodes cut off by the limits get a `+N more` marker.
7. **Render**: one Mermaid `flowchart LR` per entry point.
   - Node label: `func` name, plus `file:line` in smaller text; grouped in `subgraph` per file (or per directory with `--group dir`).
   - Edge styles: solid = resolved, dashed = guessed, dotted = ambiguous; unresolved/external leaves grey.
   - Output: `calltree-out/<entry>.mmd`, `calltree-out/CALLTREE.md` (index + each diagram in a ```mermaid block), optional `--json` with the full graph for later tools.

### CLI

```
calltree <repo> [--entry FILE:FUNC]... [--depth 6] [--max-nodes 80]
                [--lang py,ts,go] [--show-external] [--group file|dir]
                [--out calltree-out] [--json]
```

Prints a summary: files parsed, functions, edges by kind (resolved / guessed / ambiguous / unresolved), entry points found.

### Tech

- Python 3.13 project managed with uv; `tree-sitter` + per-language grammar packages (`tree-sitter-python`, `-typescript`, `-javascript`, `-go`); `tree-sitter-language-pack` 2.x changed API and downloads grammars at runtime. Console script `calltree`.
- Extractors walk the syntax tree in Python (one module per language) instead of `.scm` query files, because each call needs its enclosing function and class.
- Layout: `calltree/scan.py, resolve.py, entry.py, walk.py, render.py, cli.py`, `calltree/lang/{python,ecmascript,golang}.py`.
- Tests: pytest on small fixture repos per language (each with known call edges, including a method call, an import, a cycle, an ambiguous name), plus a snapshot test of the Mermaid output.

### Validation on real repos

Run on `Martlet-metro` (TSX), `MTL-Events` (Python) and `a private Go API` (Go); check by hand that 10 edges per repo are right and the diagrams are readable.

## Calls I made (correct any)

- Graph, not path enumeration: "all possible call stacks" grows exponentially; every stack is a path through this graph.
- Defaults: depth 6, 80 nodes per diagram, external calls hidden.
- Repo name/location: `~/dev/CallTree`, local until you ask to publish.
- Python CLI over a Node one: the tree-sitter Python bindings plus the language pack give all grammars in one install.

## Left to the builder

Exact tree-sitter queries per language, Mermaid id escaping, the ranking of fallback entry points, how base classes are found.
