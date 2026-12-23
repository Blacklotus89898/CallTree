from pathlib import Path

from calltree.lang import extract
from calltree.model import CallSite, Import

FIX = Path(__file__).parent / "fixtures"


def facts(fixture, rel):
    return extract(rel, "python", (FIX / fixture / rel).read_bytes())


def calls_of(f, caller):
    return {(c.name, c.kind, c.receiver) for c in f.calls if c.caller == caller}


def test_defs():
    f = facts("py_app", "svc/core.py")
    ids = {d.id for d in f.defs}
    assert ids == {"svc/core.py::Base.boot", "svc/core.py::Engine.start",
                   "svc/core.py::Engine.step", "svc/core.py::helper"}
    start = next(d for d in f.defs if d.id == "svc/core.py::Engine.start")
    assert start.line == 10 and start.cls == "Engine" and start.name == "start"


def test_calls_kinds():
    m = facts("py_app", "main.py")
    run = calls_of(m, "main.py::run")
    assert {("Engine", "plain", None), ("start", "member", "e"),
            ("helper", "plain", None), ("helper", "member", "core")} <= run
    c = facts("py_app", "svc/core.py")
    assert ("boot", "self", None) in calls_of(c, "svc/core.py::Engine.start")


def test_module_level_and_guard():
    m = facts("py_app", "main.py")
    assert m.has_main_guard is True
    assert ("run", "plain", None) in calls_of(m, "main.py::<module>")


def test_imports():
    m = facts("py_app", "main.py")
    assert Import("main.py", "Engine", "svc.core", "Engine") in m.imports
    assert Import("main.py", "core", "svc.core", None) in m.imports


def test_bases():
    assert facts("py_app", "svc/core.py").bases["Engine"] == ["Base"]


def test_broken_file_does_not_crash():
    f = facts("broken", "bad.py")
    assert f.errors is True
    assert "bad.py::ok" in {d.id for d in f.defs}
