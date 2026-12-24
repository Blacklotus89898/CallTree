# Code maps in DaVinci: design

2026-12-23. Status: approved by the owner (2026-12-23).

## Intent

Any agent using the DaVinci knowledge base (Claude Code, Codex, OpenCode) should be able to
ask "who calls `SnapshotFile`?" or "what does `investigate.Run` call?" about any of the owner's
repos, and get an answer that matches `main` today, without opening files. It is the first
step of a larger push: DaVinci as shared engineering memory for teams that use several AI
agents. It comes before the Warden work because it is smaller, it builds on two tools that
already work, and it helps the agents that will make the bigger Warden changes.

## Approaches (option C chosen by the owner)

- **A. A `map_repo` MCP tool in DaVinci.** The server runs CallTree on a path. Rejected: the Go
  server would start running a Python tool on arbitrary paths, and the maps go stale as soon as
  the code changes.
- **B. A skill plus `knowledge import-calltree`.** The output goes into DaVinci's own `docs/`.
  Rejected: code maps from five repos would mix with the owner's runbooks, and they go stale
  unless someone re-runs the skill.
- **C. CallTree writes search-ready pages, and DaVinci mounts them read-only (chosen).** The
  CallTree Action already runs on every push in five repos and would refresh the pages there.
  DaVinci reads them like any other corpus, and a skill covers repos without the Action. It is
  the only option where the maps stay current without anyone remembering to re-run something.

## Goals

1. A new CallTree output, `--kb`: markdown pages built for DaVinci's search and chunker.
2. The CallTree Action can write those pages, and the owner's repos turn it on.
3. DaVinci serves each repo's pages as a read-only mount that follows `main`.
4. A `map-repo` skill maps any other repo on demand, locally.

## Non-goals and anti-goals

- No new code runs inside DaVinci's server. It stays a Go markdown index; CallTree stays the
  analyser.
- Code maps never go into DaVinci's own `docs/`, which holds hand-written knowledge.
- No type-level accuracy promise. Pages keep CallTree's labels (resolved, guessed, ambiguous);
  a guessed edge must never read as certain.
- **Failure even if it works:** code maps crowd hand-written runbooks out of normal searches.
  This is measured (see Search quality), not assumed.
- A private repo's map is never committed anywhere public. Ad-hoc maps stay on the machine.

## Constraints

- CallTree: Python, tree-sitter, `uv`. The public Action is tagged `v1`. A changed default
  would change every user's output, so `--kb` is opt-in.
- CallTree's `.calltree-manifest` lists bare file names and deletes only what the last run
  wrote. Pages in subfolders need relative paths in it, and old manifests (bare names) must
  still work.
- DaVinci's chunker starts a chunk at each `#`, `##` and `###` heading. Front matter with
  `covers:` marks a doc as code-tied, and one without `last_verified` is flagged "never verified".
- DaVinci mounts (`KB_MOUNTS=name=dir;…`) are indexed at startup. A mount name must be
  lowercase `[a-z0-9-]` and must not shadow a top-level `docs/` folder (`calltree/` already
  exists there).
- Local checkouts are often on feature branches, so a mount on them would serve the wrong
  code.
- Warden pins actions by commit SHA (its AGENTS.md), so its workflow needs a SHA bump.

## Design

### 1. CallTree `--kb` output

`calltree <repo> --kb [--out docs/calltree]` writes `kb/` inside the output folder.

- **One page per source file**, `kb/<path>.md` (for example `kb/internal/store/snapshotfile.go.md`):

  ```markdown
  ---
  generated_by: calltree
  ---
  # Grove · internal/store/snapshotfile.go

  ## SnapshotFile
  Grove · `internal/store/snapshotfile.go:40` · go
  - Called by: `main` (main.go:88), `TestSnapshotFile` (snapshotfile_test.go:12)
  - Calls: `checkCopy`, `readOnlyURI`, `vacuumInto`
  - Guessed: `db.Close`? (by name only)
  - Libraries: database/sql, os
  ```

- **Repo name in every chunk.** The repo name comes from `--repo-name`, defaulting to the
  folder name. It is in each `##` body so a hit is unambiguous across mounts.
- **Methods** are headed `Class.method` (Go: `Type.Method`). Module-level code is `(module)`.
- **Callers** are listed (the inverse edges) because "who calls X" is the main question.
- **Edge labels** follow the diagrams: resolved edges are plain names, guessed ones are marked
  `?`, ambiguous ones `??` with each candidate, and unresolved ones are not listed. Libraries go
  on one line, by package. Test callers are listed after app callers.
- **Index page** `kb/INDEX.md`: the repo, the entry points, and counts.
- **Pages are deterministic.** Lists are sorted, and no page holds a date or commit ID. A page
  changes only when its file's calls change. Otherwise every push would rewrite every page, and
  the bot would make one huge commit. Git history says when a map changed.
- **No `covers:` front matter.** In DaVinci, a page with `covers:` but no `last_verified`
  shows "⚠ never verified against its code" on every hit. These pages are regenerated from
  `main` on every push, so that warning would be noise.
- **Limits:** a function with more than 50 callers lists the first 50 and the count. Files
  with no definitions get no page.
- **Manifest:** stores paths relative to the output folder, and reads old bare-name manifests
  the same way, so a re-run removes deleted files' pages.

### 2. Action

- A new input `kb` (default `"false"`). When true, the step adds `--kb`, and the commit step
  already adds everything under `out`.
- Release `v1.3.0` and move the `v1` tag. README: one paragraph and an example page.
- Turn it on, with a small PR in each repo, where the Action already commits: **Warden** (SHA
  bump), **DaVinci**, **MTL-Events**, **Petal**. **Grove** has no Action yet; it gets the
  workflow with `kb: true` (owner's choice).
  - Homelab runs summary-only and has little Go/Python/TS code, so it is not included.
  - Martlet waits for its open #236 and the owner's merge.

### 3. DaVinci mounts that follow `main`

- `scripts/code-maps.sh` and `scripts/code-maps.ps1` (both, like `kb-sync`) take a list of
  repos from `code-maps.txt` (gitignored, one `name=owner/repo` per line). For each repo:
  - a sparse, shallow clone of `main` with only `docs/calltree/kb`, in `<davinci>/code-maps/<name>/`
    (gitignored);
  - updated with `git pull --ff-only`;
  - written into `knowledge.env` as `KB_MOUNTS` entries named `code-<name>`, without touching
    other mounts (`csus=…`).
- `scripts/kb-sync` runs `code-maps` after its own pull, so maps update in the same step the
  owner already runs. As today, the session needs a restart to re-index.
- DaVinci's own pages are not mounted twice: its `docs/calltree/` is already indexed, and its
  `kb/` folder arrives there by the same Action.

### 4. `map-repo` skill

- `skills/map-repo/SKILL.md` lives in DaVinci. The setup scripts copy it to
  `~/.claude/skills/map-repo/`.
- For a repo without the Action, or a private one:
  1. Run `uvx --from git+https://github.com/Blacklotus89898/CallTree@v1 calltree <path> --kb --out <davinci>/code-maps/local-<name>`.
  2. Add the `code-local-<name>` mount.
  3. Tell the user to restart the session.
- Nothing is committed. Re-running it refreshes the map.

### Search quality

DaVinci has a search-quality test (`mcp/quality_test.go`). It runs before and after mounting
the code maps for all four repos.

- **Pass:** the existing runbook queries keep their top results, and a new set of "who calls X"
  queries finds the right function in the top 3.
- **If runbooks drop:** a follow-up gives mounts a `kind=code` flag, and code chunks are then
  searched only when `path_prefix` starts with `code-` or the query names an identifier. That
  follow-up is not built unless the measurement asks for it.

## Order (each its own PR)

1. CallTree: `--kb`, the manifest change, tests (Go, Python and TS fixtures), README.
2. CallTree: the Action's `kb` input, then release `v1.3.0` and move `v1`.
3. Turn on `kb: true` in Warden, DaVinci, MTL-Events and Petal, and add the workflow to Grove.
4. DaVinci: the `code-maps` scripts, the `kb-sync` hook and README. Then measure search quality.
5. DaVinci: the `map-repo` skill and the setup-script copy.

## Calls made without the owner (correct any)

- Pages are one per source file, not one per function or directory. That matches the chunker,
  and a file's functions stay together for `read_knowledge`.
- Dedicated sparse clones of `main`, not mounts on the working checkouts, because those are
  often on feature branches.
- Code maps appear in normal search unless the measurement shows harm.
- Homelab is left out (little code), and Martlet waits for #236.
- The skill ships in DaVinci, since it manages DaVinci's mounts.

## Left to the builder

The wording of page lines, test fixtures, script structure, and how `--repo-name` defaults on
the Action (repo name from `GITHUB_REPOSITORY`).
