"""Follow-ups deferred from the v1 review."""
from pathlib import Path

from calltree.cli import main
from calltree.lang import load_facts
from calltree.resolve import build_graph


def edges(g):
    return {(e.src, e.dst): e.kind for e in g.edges}


def write(root, files):
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return root


def graph(root):
    return build_graph(load_facts(root), root)


# 1. test fakes
def test_app_code_never_guesses_into_test_files(tmp_path):
    repo = write(tmp_path, {
        "app/net.py": "def download(resp):\n    resp.raise_for_status()\n",
        "tests/test_net.py": "class R:\n    def raise_for_status(self):\n        pass\n",
    })
    assert edges(graph(repo)) == {}


def test_tests_may_still_guess_into_app_code(tmp_path):
    repo = write(tmp_path, {
        "app/core.py": "class E:\n    def start(self):\n        pass\n",
        "tests/test_core.py": "def test_it(e):\n    e.start()\n",
    })
    assert edges(graph(repo)) == {("tests/test_core.py::test_it", "app/core.py::E.start"): "guessed"}


# 2. Go method in another file of the same package
def test_go_method_in_sibling_file_resolves(tmp_path):
    repo = write(tmp_path, {
        "go.mod": "module ex.com/m\n",
        "s/a.go": "package s\ntype S struct{}\nfunc (s *S) Run() { s.helper() }\n",
        "s/b.go": "package s\nfunc (s *S) helper() {}\n",
    })
    assert edges(graph(repo)) == {("s/a.go::S.Run", "s/b.go::S.helper"): "resolved"}


# 3. nested handlers and component wrappers
def test_nested_handler_call_resolves(tmp_path):
    repo = write(tmp_path, {"c.tsx": "export function Card() {\n  const onClick = () => { save(); };\n"
                                     "  function save() {}\n  return <button onClick={() => onClick()} />;\n}\n"})
    e = edges(graph(repo))
    assert e[("c.tsx::Card", "c.tsx::Card.onClick")] == "resolved"
    assert e[("c.tsx::Card.onClick", "c.tsx::Card.save")] == "resolved"


def test_memo_and_forwardref_components_are_defs(tmp_path):
    repo = write(tmp_path, {
        "w.tsx": 'import { memo, forwardRef } from "react";\n'
                 "export const Chip = memo(function Chip() { return <Dot />; });\n"
                 "export const Field = forwardRef((props, ref) => <Dot />);\n"
                 "function Dot() { return null; }\n"
                 "export function Page() { return <><Chip /><Field /></>; }\n",
    })
    e = edges(graph(repo))
    assert e[("w.tsx::Page", "w.tsx::Chip")] == "resolved"
    assert e[("w.tsx::Page", "w.tsx::Field")] == "resolved"
    assert e[("w.tsx::Chip", "w.tsx::Dot")] == "resolved"


def test_dynamic_import_component_links_to_module(tmp_path):
    repo = write(tmp_path, {
        "Map.tsx": "export default function Map() { return null; }\n",
        "page.tsx": 'import dynamic from "next/dynamic";\nconst Lazy = dynamic(() => import("./Map"), { ssr: false });\n'
                    "export default function Page() { return <Lazy />; }\n",
    })
    assert edges(graph(repo))[("page.tsx::Page", "Map.tsx::Map")] == "resolved"


# 4. --entry edge cases
def test_entry_with_dot_slash_and_absolute_path(tmp_path):
    repo = write(tmp_path / "r", {"main.py": "def go():\n    pass\n"})
    assert main([str(repo), "--entry", "./main.py:go", "--out", str(tmp_path / "o1")]) == 0
    assert (tmp_path / "o1" / "main_py_go.mmd").is_file()
    assert main([str(repo), "--entry", f"{repo / 'main.py'}:go", "--out", str(tmp_path / "o2")]) == 0
    assert (tmp_path / "o2" / "main_py_go.mmd").is_file()


def test_entry_no_match_exits_nonzero(tmp_path, capsys):
    repo = write(tmp_path / "r", {"main.py": "def go():\n    pass\n"})
    assert main([str(repo), "--entry", "nope.py:x", "--out", str(tmp_path / "o")]) == 1
    assert "nope.py:x" in capsys.readouterr().err


# 5. slugs and stale outputs
def test_slug_collisions_get_distinct_files(tmp_path):
    repo = write(tmp_path / "r", {"a-b.py": "def f():\n    pass\n", "a_b.py": "def f():\n    pass\n"})
    assert main([str(repo), "--entry", "a-b.py:f", "--entry", "a_b.py:f", "--out", str(tmp_path / "o")]) == 0
    assert len(list((tmp_path / "o").glob("*.mmd"))) == 2


def test_stale_outputs_removed_but_user_files_kept(tmp_path):
    repo = write(tmp_path / "r", {"a.py": "def f():\n    pass\n", "b.py": "def g():\n    pass\n"})
    out = tmp_path / "o"
    main([str(repo), "--entry", "a.py:f", "--out", str(out)])
    (out / "mine.mmd").write_text("keep me")
    main([str(repo), "--entry", "b.py:g", "--out", str(out)])
    names = {p.name for p in out.glob("*.mmd")}
    assert names == {"b_py_g.mmd", "mine.mmd"}


# 6. index for many diagrams
def test_calltree_md_starts_with_index_table(tmp_path):
    repo = write(tmp_path / "r", {"a.py": "def f():\n    g()\n\ndef g():\n    pass\n", "b.py": "def h():\n    pass\n"})
    main([str(repo), "--entry", "a.py:f", "--entry", "b.py:h", "--out", str(tmp_path / "o")])
    md = (tmp_path / "o" / "CALLTREE.md").read_text(encoding="utf-8")
    index = md.split("```mermaid")[0]
    assert "| Entry point | Functions |" in index
    assert "[`a.py::f`](#" in index and "| 2 |" in index


def test_member_guesses_only_consider_methods(tmp_path):
    repo = write(tmp_path, {
        "ics.py": "def _event():\n    def get(k):\n        pass\n    return get\n\ndef top():\n    pass\n",
        "p.py": "def parse(data):\n    data.get('x')\n    data.top()\n",
    })
    assert edges(graph(repo)) == {}
