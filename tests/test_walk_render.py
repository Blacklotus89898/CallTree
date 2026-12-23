import json
import re
from pathlib import Path

import pytest

from calltree.lang import load_facts
from calltree.model import Definition, Edge, FileFacts, Graph
from calltree.render import to_mermaid, write_outputs
from calltree.resolve import build_graph
from calltree.walk import walk

FIX = Path(__file__).parent / "fixtures"
SNAP = Path(__file__).parent / "snapshots" / "py_app_main.mmd"
ENTRY = "main.py::<module>"


@pytest.fixture(scope="module")
def py_graph():
    repo = FIX / "py_app"
    return build_graph(load_facts(repo), repo)


def test_walk_depth(py_graph):
    sub = walk(py_graph, ENTRY, depth=1, max_nodes=80, show_external=False)
    assert set(sub.nodes) == {ENTRY, "main.py::run"}
    assert sub.truncated["main.py::run"] == 2


def test_walk_cycle_once(py_graph):
    sub = walk(py_graph, ENTRY, depth=6, max_nodes=80, show_external=False)
    assert sub.nodes.count("svc/core.py::Engine.start") == 1
    assert any(e.src == "svc/core.py::Engine.step" and e.dst == "svc/core.py::Engine.start" for e in sub.edges)


def test_walk_max_nodes(py_graph):
    sub = walk(py_graph, ENTRY, depth=6, max_nodes=2, show_external=False)
    assert len(sub.nodes) == 2 and sub.truncated


def test_external_hidden_default(py_graph):
    assert not any(n.startswith("ext::") for n in walk(py_graph, ENTRY, 6, 80, False).nodes)
    assert "ext::os" in walk(py_graph, ENTRY, 6, 80, True).nodes


def test_mermaid_snapshot(py_graph):
    out = to_mermaid(walk(py_graph, ENTRY, 6, 80, True), py_graph, "file")
    assert out == SNAP.read_text(encoding="utf-8")


def test_mermaid_styles(py_graph):
    out = to_mermaid(walk(py_graph, ENTRY, 6, 80, True), py_graph, "file")
    assert "-->" in out and "-.->|?|" in out  # resolved + guessed (run -> Engine.start)
    assert ":::faint" in out and "classDef faint" in out  # ext::os
    g = Graph({}, [Edge("a.py::<module>", "x.py::f", "ambiguous")], {})
    assert "-.->|??|" in to_mermaid(walk(g, "a.py::<module>", 6, 80, False), g, "file")


def test_mermaid_escaping():
    d = Definition('my dir/x.ts::$on<T>', '$on<T>', None, "my dir/x.ts", 3, "typescript")
    q = Definition('my dir/x.ts::say"hi"', 'say"hi"', None, "my dir/x.ts", 4, "typescript")
    g = Graph({d.id: d, q.id: q}, [Edge(d.id, q.id, "resolved")], {"my dir/x.ts": FileFacts("my dir/x.ts", "typescript")})
    out = to_mermaid(walk(g, d.id, 6, 80, False), g, "file")
    ids = re.findall(r"^\s*(\w+)\[", out, re.M)
    assert ids and all(re.fullmatch(r"[A-Za-z0-9_]+", i) for i in ids)
    assert "$on&lt;T&gt;" in out and "say#quot;hi#quot;" in out
    assert "<T>" not in out


def test_outputs(py_graph, tmp_path):
    subs = [walk(py_graph, ENTRY, 6, 80, False)]
    paths = write_outputs(subs, py_graph, tmp_path, "file", as_json=True)
    names = {p.name for p in paths}
    assert {"main_py_module.mmd", "CALLTREE.md", "graph.json"} <= names
    md = (tmp_path / "CALLTREE.md").read_text(encoding="utf-8")
    assert md.count("```mermaid") == 1
    data = json.loads((tmp_path / "graph.json").read_text(encoding="utf-8"))
    assert set(data) >= {"defs", "edges"}
