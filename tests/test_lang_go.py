from pathlib import Path

from calltree.lang import extract
from calltree.model import Import

FIX = Path(__file__).parent / "fixtures" / "go_app"


def facts(rel):
    return extract(rel, "go", (FIX / rel).read_bytes())


def calls_of(f, caller):
    return {(c.name, c.kind, c.receiver) for c in f.calls if c.caller == caller}


def test_go_defs():
    ids = {d.id for d in facts("main.go").defs} | {d.id for d in facts("internal/store/store.go").defs}
    assert ids == {"main.go::main", "main.go::run", "internal/store/store.go::New",
                   "internal/store/store.go::Store.Save", "internal/store/store.go::Store.flush"}


def test_go_calls():
    m = calls_of(facts("main.go"), "main.go::main")
    assert {("New", "member", "store"), ("Save", "member", "s"), ("run", "plain", None)} <= m
    st = facts("internal/store/store.go")
    assert ("flush", "member", "s") in calls_of(st, "internal/store/store.go::Store.Save")
    assert st.receivers["internal/store/store.go::Store.Save"] == "s"


def test_go_package():
    f = facts("main.go")
    assert f.package == "main"
    assert Import("main.go", "store", "example.com/app/internal/store", None) in f.imports
