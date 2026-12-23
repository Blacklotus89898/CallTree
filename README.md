# CallTree

Point it at a repo; it finds the entry points and writes a Mermaid graph of what calls what from each one, so you can follow any call path without opening every file.

Languages: Python, TypeScript / TSX / JavaScript (incl. JSX components), Go. No build or installed dependencies needed in the target repo.

## Install / run

```bash
uv tool install .          # or: uv run calltree ...
calltree ~/dev/some-repo   # writes ./calltree-out/
```

Output: one `<entry>.mmd` per entry point and `CALLTREE.md` with all diagrams (renders on GitHub). `--json` adds `graph.json` with every definition and edge.

```
calltree <repo> [--entry FILE:FUNC]... [--depth 6] [--max-nodes 80]
                [--lang py,ts,js,go] [--show-external] [--group file|dir]
                [--out calltree-out] [--json]
```

`--entry` replaces auto-detection (`FILE` alone = that file's module-level code).

## Entry points found automatically

- Python: `if __name__ == "__main__":`, `main.py` / `app.py` / `manage.py` / `__main__.py`, `[project.scripts]`.
- TS/JS: `package.json` `main` / `bin` / `scripts.start` files, Next.js `app/**/page|layout`, `pages/**`, `app/**/route` HTTP handlers, files calling `.listen(` at top level.
- Go: `func main` in `package main`.
- None found: functions nobody calls, ranked by how many calls they make (top 5), with a warning.

## Reading the graph

| Edge | Meaning |
|------|---------|
| `-->` | resolved through scope, imports, `self`/`this`, base classes, Go packages |
| `-.->` `?` | guessed: `obj.f()` with unknown `obj`, only one function named `f` in the repo |
| `-.->` `??` | ambiguous: 2–3 functions named `f`, an edge to each |
| grey `? f` | unresolved: more than 3 candidates |
| grey `ext: pkg` | library call (hidden unless `--show-external`) |
| grey `+N more` | callees cut off by `--depth` / `--max-nodes` |

Each function appears once; recursion and cycles are edges back.

## Limits

Resolution is by name and imports, not types. Calls on objects whose type is unknown are guessed by method name, so a DOM `el.remove()` can match a repo method called `remove` (shown as `??`, not as certain). Calls to names not defined or imported in the repo (builtins, globals) are dropped.

## Validation (2026-12-23)

| Repo | Files | Functions | Edges (resolved / guessed / ambiguous / unresolved / external) | Entries | Time |
|------|------:|----------:|------|--------:|-----:|
| Martlet-metro (TSX, Next.js) | 440 | 1471 | 2231 / 313 / 124 / 142 / 568 | 50 | ~2 s |
| MTL-Events (Python + JS) | 47 | 309 | 404 / 34 / 66 / 45 / 143 | 8 | <1 s |
| MediaFlux-API (Go) | 62 | 197 | 327 / 27 / 0 / 0 / 250 | 1 | ~1 s |

10 sampled edges per repo checked by hand against the source: 28/30 right; the 2 wrong ones were both marked ambiguous (DOM `.remove()`, `requests` `raise_for_status` matched test fakes). Found and fixed during validation: `tsconfig.json` globs like `"@/*"` / `"**/*.ts"` were read as comments, which hid every `@/` import.
