from pathlib import Path

from calltree.lang import load_facts
from calltree.model import CallSite, Definition, FileFacts
from calltree.resolve import build_graph

FIX = Path(__file__).parent / "fixtures"


def graph_of(name):
    repo = FIX / name
    return build_graph(load_facts(repo), repo)


def edges(g):
    return {(e.src, e.dst): e.kind for e in g.edges}


def test_py_resolution():
    e = edges(graph_of("py_app"))
    assert e[("main.py::run", "svc/core.py::helper")] == "resolved"
    assert e[("main.py::run", "svc/core.py::Engine.start")] == "guessed"
    assert e[("svc/core.py::Engine.start", "svc/core.py::Base.boot")] == "resolved"
    assert e[("svc/core.py::Engine.step", "svc/core.py::Engine.start")] == "resolved"
    assert e[("svc/core.py::helper", "ext::os")] == "external"
    assert e[("main.py::<module>", "main.py::run")] == "resolved"


def test_constructor_without_init_has_no_edge():
    e = edges(graph_of("py_app"))
    assert not any(src == "main.py::run" and "Engine" in dst and "start" not in dst for src, dst in e)


def test_ts_resolution():
    e = edges(graph_of("ts_app"))
    assert e[("src/index.ts::start", "src/lib/util.ts::fmt")] == "resolved"
    assert e[("app/page.tsx::Page", "app/Button.tsx::Button")] == "resolved"
    assert e[("src/index.ts::Server.listen", "src/index.ts::Server.log")] == "resolved"


def test_go_resolution():
    e = edges(graph_of("go_app"))
    assert e[("main.go::main", "internal/store/store.go::New")] == "resolved"
    assert e[("internal/store/store.go::Store.Save", "internal/store/store.go::Store.flush")] == "resolved"
    assert e[("main.go::main", "main.go::run")] == "resolved"


def _render_repo(n_defs):
    facts = []
    for i in range(n_defs):
        p = f"m{i}.py"
        facts.append(FileFacts(p, "python", defs=[Definition(f"{p}::V.render", "render", "V", p, 1, "python")]))
    caller = FileFacts("c.py", "python", defs=[Definition("c.py::go", "go", None, "c.py", 1, "python")],
                       calls=[CallSite("c.py::go", "render", "x", "member", 2)])
    return facts + [caller]


def test_name_fanout_capped(tmp_path):
    g5 = build_graph(_render_repo(5), tmp_path)
    assert edges(g5) == {("c.py::go", "?::render"): "unresolved"}
    g2 = build_graph(_render_repo(2), tmp_path)
    assert edges(g2) == {("c.py::go", "m0.py::V.render"): "ambiguous", ("c.py::go", "m1.py::V.render"): "ambiguous"}


def test_plain_prefers_local(tmp_path):
    facts = _render_repo(5)
    facts[-1].defs.append(Definition("c.py::render", "render", None, "c.py", 5, "python"))
    facts[-1].calls[0] = CallSite("c.py::go", "render", None, "plain", 2)
    assert edges(build_graph(facts, tmp_path)) == {("c.py::go", "c.py::render"): "resolved"}


def test_tsconfig_globs_are_not_comments(tmp_path):
    from calltree.lang import load_facts
    (tmp_path / "tsconfig.json").write_text(
        '{\n  // comment\n  "compilerOptions": { /* block */ "paths": { "@/*": ["./*"] }, },\n'
        '  "include": ["**/*.ts", "**/*.tsx"]\n}\n')
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib/a.ts").write_text("export function load() {}\n")
    (tmp_path / "page.tsx").write_text('import { load } from "@/lib/a";\nexport default function P() { load(); }\n')
    g = build_graph(load_facts(tmp_path), tmp_path)
    assert edges(g) == {("page.tsx::P", "lib/a.ts::load"): "resolved"}
