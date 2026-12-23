from pathlib import Path

from calltree.lang import extract
from calltree.model import Import

FIX = Path(__file__).parent / "fixtures" / "ts_app"


def facts(rel, lang=None):
    lang = lang or ("tsx" if rel.endswith(".tsx") else "typescript")
    return extract(rel, lang, (FIX / rel).read_bytes())


def calls_of(f, caller):
    return {(c.name, c.kind, c.receiver) for c in f.calls if c.caller == caller}


def test_arrow_and_class_defs():
    ids = {d.id for d in facts("src/index.ts").defs}
    assert {"src/index.ts::start", "src/index.ts::Server.listen", "src/index.ts::Server.log"} <= ids


def test_calls():
    f = facts("src/index.ts")
    start = calls_of(f, "src/index.ts::start")
    assert {("fmt", "plain", None), ("fmt", "member", "U"), ("listen", "member", "new Server()")} <= start
    assert ("log", "self", None) in calls_of(f, "src/index.ts::Server.listen")
    assert ("start", "plain", None) in calls_of(f, "src/index.ts::<module>")


def test_new_is_call_to_class():
    assert ("Server", "plain", None) in calls_of(facts("src/index.ts"), "src/index.ts::start")


def test_jsx_is_call():
    page = calls_of(facts("app/page.tsx"), "app/page.tsx::Page")
    assert ("Button", "plain", None) in page
    assert not any(name == "div" for name, _, _ in calls_of(facts("app/Button.tsx"), "app/Button.tsx::Button"))


def test_imports():
    f = facts("src/index.ts")
    assert Import("src/index.ts", "fmt", "@/lib/util", "fmt") in f.imports
    assert Import("src/index.ts", "U", "./lib/util", None) in f.imports
    assert Import("app/page.tsx", "Button", "./Button", "default") in facts("app/page.tsx").imports


def test_default_export_def():
    assert "app/Button.tsx::Button" in {d.id for d in facts("app/Button.tsx").defs}


def test_js_grammar_parses_jsx():
    f = extract("a.jsx", "javascript", b"function App() { return <Foo/>; }\n")
    assert ("Foo", "plain", None) in calls_of(f, "a.jsx::App")
