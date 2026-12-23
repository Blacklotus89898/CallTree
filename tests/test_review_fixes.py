"""Regression tests for the final-review findings."""
import time

from calltree.lang import extract, load_facts
from calltree.model import CallSite, Definition, FileFacts
from calltree.resolve import build_graph


def edges(g):
    return {(e.src, e.dst): e.kind for e in g.edges}


def write(root, files):
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return root


def test_go_resolution_scales_linearly(tmp_path):
    (tmp_path / "go.mod").write_text("module ex.com/m\n")
    facts = []
    n = 1000
    for i in range(n):
        p = f"p/f{i}.go"
        facts.append(FileFacts(p, "go", package="p",
                               defs=[Definition(f"{p}::f{i}", f"f{i}", None, p, 1, "go")],
                               calls=[CallSite(f"{p}::f{i}", f"f{(i + k) % n}", None, "plain", 2) for k in range(1, 21)]))
    t = time.perf_counter()
    g = build_graph(facts, tmp_path)
    assert time.perf_counter() - t < 3
    assert len(g.edges) == n * 20


def test_chained_call_on_external_import_is_external(tmp_path):
    repo = write(tmp_path, {
        "go.mod": "module ex.com/m\n",
        "main.go": 'package main\nimport "github.com/google/uuid"\nfunc main() { _ = uuid.New().String() }\n',
        "t.go": "package main\ntype PlatformType int\nfunc (p PlatformType) String() string { return \"\" }\n",
    })
    e = edges(build_graph(load_facts(repo), repo))
    assert ("main.go::main", "main.go::PlatformType.String") not in e
    assert ("main.go::main", "t.go::PlatformType.String") not in e
    assert e.get(("main.go::main", "ext::github.com/google/uuid")) == "external"


def test_unknown_call_chain_is_not_guessed(tmp_path):
    repo = write(tmp_path, {
        "a.go": "package main\nfunc run(tx int) { tx.Where(1).Delete() }\n",
        "s3.go": "package main\ntype S3 struct{}\nfunc (s *S3) Delete() {}\n",
    })
    assert not any(dst.endswith("Delete") for _, dst in edges(build_graph(load_facts(repo), repo)))


def test_new_expression_receiver_resolves_to_class_method(tmp_path):
    repo = write(tmp_path, {"a.ts": "class S { listen() {} }\nfunction go() { new S().listen(); }\n"})
    assert edges(build_graph(load_facts(repo), repo))[("a.ts::go", "a.ts::S.listen")] == "resolved"


def test_no_cross_language_guesses(tmp_path):
    repo = write(tmp_path, {
        "t.py": "def check(d):\n    d.update()\n",
        "board.js": "function update() {}\n",
    })
    assert edges(build_graph(load_facts(repo), repo)) == {}


def test_ts_barrel_reexports(tmp_path):
    repo = write(tmp_path, {
        "lib/foo.ts": "export function foo() {}\n",
        "lib/bar.ts": "export function baz() {}\n",
        "lib/index.ts": 'export { foo } from "./foo";\nexport * from "./bar";\n',
        "page.ts": 'import { foo, baz } from "./lib";\nfunction p() { foo(); baz(); }\n',
    })
    e = edges(build_graph(load_facts(repo), repo))
    assert e[("page.ts::p", "lib/foo.ts::foo")] == "resolved"
    assert e[("page.ts::p", "lib/bar.ts::baz")] == "resolved"


def test_python_relative_module_without_init(tmp_path):
    repo = write(tmp_path, {
        "pkg/main.py": "from . import helpers\n\ndef run():\n    helpers.h()\n",
        "pkg/helpers.py": "def h():\n    pass\n",
    })
    assert edges(build_graph(load_facts(repo), repo)) == {("pkg/main.py::run", "pkg/helpers.py::h"): "resolved"}


def test_go_versioned_import_local_names():
    f = extract("m.go", "go", b'package main\nimport (\n "github.com/go-chi/chi/v5"\n "gopkg.in/yaml.v3"\n)\n')
    assert {i.local for i in f.imports} == {"chi", "yaml"}


def test_python_import_dotted_binds_head(tmp_path):
    repo = write(tmp_path, {
        "a.py": "import os.path\n\ndef run():\n    os.path.join('a')\n",
        "b.py": "def join(x):\n    pass\n",
    })
    assert edges(build_graph(load_facts(repo), repo)) == {("a.py::run", "ext::os"): "external"}
