from pathlib import Path

from calltree.entry import find_entries
from calltree.lang import load_facts
from calltree.resolve import build_graph

FIX = Path(__file__).parent / "fixtures"


def entries(name, explicit=()):
    repo = FIX / name
    return find_entries(build_graph(load_facts(repo), repo), repo, list(explicit))


def test_py_main_guard():
    assert entries("py_app") == (["main.py::<module>"], [])


def test_ts_package_main_and_next_page():
    found, _ = entries("ts_app")
    assert "app/page.tsx::Page" in found
    assert "src/index.ts::<module>" in found
    assert "src/index.ts::Server.listen" not in found


def test_go_main():
    assert entries("go_app") == (["main.go::main"], [])


def test_fallback_when_no_entry():
    found, warnings = entries("noentry")
    assert found == ["a.py::f"]
    assert any("no entry point" in w for w in warnings)


def test_explicit_entry_replaces_auto():
    assert entries("py_app", ["svc/core.py:helper"]) == (["svc/core.py::helper"], [])


def test_explicit_unknown_warns():
    found, warnings = entries("py_app", ["nope.py:x"])
    assert found == [] and any("nope.py:x" in w for w in warnings)
