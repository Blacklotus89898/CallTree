"""Cases from the Codex review of PRs #1 and #2."""
from calltree.entry import find_entries
from calltree.lang import load_facts
from calltree.resolve import build_graph


def write(root, files):
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return root


def graph(root):
    return build_graph(load_facts(root), root)


def edges(g):
    return {(e.src, e.dst): e.kind for e in g.edges if e.kind != "external"}


def test_default_import_follows_the_actual_default_export(tmp_path):
    g = graph(write(tmp_path, {
        "A.ts": "export function helper() {}\nexport default function Actual() {}\n",
        "B.ts": "import Alias from './A';\nexport function f() { Alias(); }\n",
        "C.ts": "import helper from './A';\nexport function g() { helper(); }\n",
    }))
    assert edges(g) == {("B.ts::f", "A.ts::Actual"): "resolved", ("C.ts::g", "A.ts::Actual"): "resolved"}


def test_default_export_by_name_and_by_clause(tmp_path):
    g = graph(write(tmp_path, {
        "P.ts": "function helper() {}\nfunction Page() {}\nexport default Page;\n",
        "Q.ts": "function other() {}\nfunction Q() {}\nexport { Q as default };\n",
        "use.ts": "import X from './P';\nimport Y from './Q';\nexport function u() { X(); Y(); }\n",
    }))
    assert edges(g) == {("use.ts::u", "P.ts::Page"): "resolved", ("use.ts::u", "Q.ts::Q"): "resolved"}


def test_unknown_default_export_gives_no_edge(tmp_path):
    g = graph(write(tmp_path, {
        "A.ts": "function only() {}\nexport default connect(only);\n",
        "B.ts": "import Thing from './A';\nexport function f() { Thing(); }\n",
    }))
    assert not [k for k in edges(g) if k[0] == "B.ts::f"]  # Thing() is not guessed as `only`


def test_nested_function_wins_over_global_of_same_name(tmp_path):
    g = graph(write(tmp_path, {
        "m.py": "def inner():\n    pass\n\ndef outer():\n    def inner():\n        pass\n    inner()\n",
        "m.ts": "function inner() {}\nexport function outer() { function inner() {} inner(); }\n",
    }))
    e = edges(g)
    assert e == {("m.py::outer", "m.py::outer.inner"): "resolved", ("m.ts::outer", "m.ts::outer.inner"): "resolved"}


def test_next_page_entry_is_the_default_export(tmp_path):
    repo = write(tmp_path, {
        "app/page.tsx": "function Helper() { return null; }\nexport default function Page() { return <Helper />; }\n",
        "app/about/page.tsx": "export default function about() { return null; }\n",
    })
    g = graph(repo)
    ids, _ = find_entries(g, repo, [])
    assert "app/page.tsx::Page" in ids and "app/page.tsx::Helper" not in ids
    assert "app/about/page.tsx::about" in ids


def test_function_local_lazy_binding_does_not_shadow_file_import(tmp_path):
    g = graph(write(tmp_path, {
        "A.tsx": "export default function A() { return null; }\n",
        "B.tsx": "export default function B() { return null; }\n",
        "p.tsx": "import Card from './A';\nimport dynamic from 'next/dynamic';\n"
                 "function X() { const Card = dynamic(() => import('./B')); return <Card />; }\n"
                 "export function Y() { return <Card />; }\n",
    }))
    e = edges(g)
    assert e[("p.tsx::Y", "A.tsx::A")] == "resolved"
    assert ("p.tsx::Y", "B.tsx::B") not in e


def test_lazy_loader_uses_the_selected_export(tmp_path):
    g = graph(write(tmp_path, {
        "w.tsx": "export function Named() { return null; }\nexport default function () { return null; }\n",
        "p.tsx": "import dynamic from 'next/dynamic';\n"
                 "const L = dynamic(() => import('./w').then(m => m.Named));\n"
                 "const M = dynamic(() => import('./w').then(m => wrap(m)));\n"
                 "export function P() { return <><L /><M /></>; }\n",
    }))
    e = edges(g)
    assert e[("p.tsx::P", "w.tsx::Named")] == "resolved"
    assert ("p.tsx::P", "w.tsx::default") not in e
