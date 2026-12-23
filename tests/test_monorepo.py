"""Vendored files and workspace packages (found on a Backstage app)."""
from calltree.lang import load_facts
from calltree.entry import find_entries
from calltree.resolve import build_graph
from calltree.scan import scan_files


def write(root, files):
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return root


def test_vendored_and_generated_files_are_skipped(tmp_path):
    repo = write(tmp_path, {
        ".yarn/releases/yarn-4.cjs": "function a() {}\n",
        ".pnp.cjs": "function b() {}\n",
        "lib/x.min.js": "function c() {}\n",
        "big.js": "function d() {}\n" + "// pad\n" * 90000,
        "src/real.ts": "export function e() {}\n",
    })
    assert [p for p, _ in scan_files(repo)] == ["src/real.ts"]


def test_workspace_packages_use_src_index_when_main_is_built(tmp_path):
    repo = write(tmp_path, {
        "package.json": '{"workspaces": ["packages/*"], "scripts": {"start": "backstage-cli repo start"}}',
        "packages/backend/package.json": '{"main": "dist/index.cjs.js", "scripts": {"start": "backstage-cli package start"}}',
        "packages/backend/src/index.ts": "import { boot } from './boot';\nboot();\n",
        "packages/backend/src/boot.ts": "export function boot() {}\n",
        "packages/app/package.json": '{"main": "src/main.tsx"}',
        "packages/app/src/main.tsx": "export function App() { return null; }\nApp();\n",
        "packages/lib/package.json": '{"name": "lib"}',
    })
    g = build_graph(load_facts(repo), repo)
    ids, _ = find_entries(g, repo, [])
    assert "packages/backend/src/index.ts::<module>" in ids
    assert "packages/app/src/main.tsx::<module>" in ids
    assert not any(i.startswith("packages/lib/") for i in ids)


def test_dynamic_import_of_repo_file_links_to_its_module(tmp_path):
    repo = write(tmp_path, {
        "src/index.ts": "backend.add(import('./modules/petal'));\nbackend.add(import('@scope/plugin'));\n",
        "src/modules/petal.ts": "export function setup() {}\nsetup();\n",
    })
    g = build_graph(load_facts(repo), repo)
    e = {(x.src, x.dst): x.kind for x in g.edges}
    assert e[("src/index.ts::<module>", "src/modules/petal.ts::<module>")] == "resolved"
    assert e[("src/modules/petal.ts::<module>", "src/modules/petal.ts::setup")] == "resolved"
    assert e[("src/index.ts::<module>", "ext::@scope/plugin")] == "external"


def test_common_interface_methods_are_never_guessed(tmp_path):
    repo = write(tmp_path, {
        "go.mod": "module ex.com/m\n",
        "e/e.go": "package e\ntype TimeoutError struct{}\nfunc (t TimeoutError) Error() string { return \"\" }\n"
                  "type J struct{}\nfunc (j *J) Close() {}\nfunc (j *J) Append() {}\n",
        "u/u.go": "package u\nfunc Use(err error, srv X, j Y) {\n  _ = err.Error()\n  srv.Close()\n  j.Append()\n}\n",
        "w.ts": "class A { toString() { return ''; } }\nexport function f(x) { x.toString(); }\n",
    })
    e = {(x.src, x.dst): x.kind for x in build_graph(load_facts(repo), repo).edges}
    assert e == {("u/u.go::Use", "e/e.go::J.Append"): "guessed"}
