# CallTree

Point it at a repo; it finds the entry points and writes a Mermaid graph of what calls what from each one, so you can follow any call path without opening every file.

Languages: Python, TypeScript / TSX / JavaScript (incl. JSX components), Go. No build or installed dependencies needed in the target repo.

## Install / run

```bash
uv tool install .          # or: uv run calltree ...
calltree ~/dev/some-repo   # writes ./calltree-out/
```

Output: one `<entry>.mmd` per entry point and `CALLTREE.md`: an index table of entry points, then every diagram (renders on GitHub). Re-running into the same `--out` removes only files the previous run wrote (listed in `.calltree-manifest`). `--json` adds `graph.json` with every definition and edge.

```
calltree <repo> [--entry FILE:FUNC]... [--depth 6] [--max-nodes 80]
                [--lang py,ts,js,go] [--show-external] [--group file|dir]
                [--out calltree-out] [--json] [--kb] [--repo-name NAME]
```

`--entry` replaces auto-detection (`FILE` alone = that file's module-level code).

## Pages for a knowledge base (`--kb`)

`--kb` also writes `kb/`: one markdown page per source file, plus `kb/INDEX.md`. Each function gets a `##` section that says where it is, who calls it, what it calls, and which libraries it uses. That way a knowledge-base search (for example [DaVinci](https://github.com/Blacklotus89898/DaVinci)) can answer "who calls X?" for this repo. `--repo-name` sets the repo name shown in every section (default: the folder name).

```markdown
## Engine.start
Demo · `svc/core.py:10` · python
- Called by: `Engine.step` (svc/core.py:14), `run`? (main.py:5)
- Calls: `Base.boot`, `Engine.step`
```

The marks match the diagrams: `?` = guessed by name, `??` = ambiguous. Unresolved calls are left out, and callers in test files go on a separate `Tests:` line. Lists stop after 50 names. Pages hold no dates or commit IDs, so a re-run only changes the pages whose calls changed.

## Entry points found automatically

- Python: `if __name__ == "__main__":`, `main.py` / `app.py` / `manage.py` / `__main__.py`, `[project.scripts]`.
- TS/JS: `package.json` `main` / `bin` / `scripts.start` files, Next.js `app/**/page|layout`, `pages/**`, `app/**/route` HTTP handlers, files calling `.listen(` at top level.
- Go: `func main` in `package main`.
- None found: functions nobody calls, ranked by how many calls they make (top 5), with a warning.

## Reading the graph

| Edge | Meaning |
|------|---------|
| `-->` | resolved through scope, imports, `self`/`this`, base classes, Go packages and Go types |
| `-.->\|registers\|` | a function handed over for something else to call: methods in an object passed to a call (`register(env) {…}`), functions passed by name (`app.get("/", handler)`, `onClick={save}`, Go `mux.HandleFunc("/x", s.handleX)`), Python route decorators (`@app.get`) |
| `-.->` `?` | guessed: `obj.f()` with unknown `obj`, only one method named `f` in the repo (same language; app code never matches test files) |
| `-.->` `??` | ambiguous: 2–3 methods named `f`, an edge to each |
| grey `? f` | unresolved: more than 3 candidates |
| grey `ext: pkg` | library call (hidden unless `--show-external`) |
| grey `+N more` | callees cut off by `--depth` / `--max-nodes` |

Each function appears once; recursion and cycles are edges back.

## Limits

Importing a repo file runs its top-level code, so a module links to the files it imports when their top level calls or registers repo code (or imports a file that does). `import("./X").then(m => m.Name)` and `<m.Name />` link to `Name` itself. Registration links are kept only when they resolve to a repo function; nothing is guessed.

Resolution is by name and imports. Go also uses declared types: `s.store.Get()` follows the receiver's struct field types, and parameters and `x := &T{}` / `var x T` locals are typed too, so library-typed values (`db *gorm.DB`) give library edges instead of guesses. Interface-typed values, and names declared more than once with different types, are still guessed. Other calls on objects whose type is unknown are guessed by method name, so a library object's `db.Delete()` can match a repo method called `Delete` (shown as `?`, not as certain). Call chains (`a.b().c()`) are not guessed. Calls to names not defined or imported in the repo (builtins, globals) are dropped.

Also understood: functions nested inside a function or component (`const onClick = () => …`), React `memo` / `forwardRef` wrappers, and `dynamic(() => import("./X"))` / `lazy(...)` components.

## Validation (2026-12-23)

| Repo | Files | Functions | Edges (resolved / guessed / ambiguous / unresolved / external) | Entries | Time |
|------|------:|----------:|------|--------:|-----:|
| Martlet-metro (TSX, Next.js) | 440 | 1471 | 2461 / 27 / 0 / 0 / 564 | 50 | ~2 s |
| MTL-Events (Python + JS) | 47 | 309 | 413 / 25 / 5 / 0 / 144 | 8 | <1 s |
| Private Go API (Go) | 62 | 197 | 327 / 23 / 0 / 0 / 254 | 1 | ~1 s |

10 sampled edges per repo checked by hand against the source: 28/30 right; the 2 wrong ones were both marked ambiguous (DOM `.remove()`, `requests` `raise_for_status` matched test fakes). Found and fixed during validation: `tsconfig.json` globs like `"@/*"` / `"**/*.ts"` were read as comments, which hid every `@/` import.

## GitHub Action

Regenerates the diagrams on every push to `main` and commits them to `docs/calltree/` when they change. The bot's commit carries `[skip ci]` and, being made with `GITHUB_TOKEN`, never triggers workflows. On pull requests it only shows the diagrams on the run's summary page. Set `kb: "true"` under `with:` to also commit the [`--kb` pages](#pages-for-a-knowledge-base---kb), named after the repo.

```yaml
# .github/workflows/calltree.yml
name: Call graphs
on:
  push: {branches: [main]}
  pull_request:
  workflow_dispatch:
permissions:
  contents: write
concurrency:
  group: calltree-${{ github.ref }}
  cancel-in-progress: true
jobs:
  calltree:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: Blacklotus89898/CallTree@v1
        with:
          commit: ${{ github.event_name == 'push' }}
          # args: --depth 8 --lang py
```

Inputs: `path` (default `.`), `out` (default `docs/calltree`), `args` (extra flags), `commit`, `summary`.

## License

MIT, see [LICENSE](LICENSE).
