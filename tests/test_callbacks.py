"""Framework callbacks, module loading and lazy loaders."""
from calltree.lang import load_facts
from calltree.resolve import build_graph

GO_MOD = "module ex.com/m\n"


def write(root, files):
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return root


def edges(root):
    return {(e.src, e.dst): e.kind for e in build_graph(load_facts(root), root).edges if e.kind != "external"}


# ---------- TS/JS ----------
def test_object_methods_handed_to_a_call_are_callbacks(tmp_path):
    e = edges(write(tmp_path, {"petal.ts": (
        "import { createBackendModule } from '@backstage/backend-plugin-api';\n"
        "function createAction() { return 1; }\n"
        "export default createBackendModule({\n"
        "  register(env) {\n"
        "    env.registerInit({ deps: {}, async init({ scaffolder }) { scaffolder.addActions(createAction()); } });\n"
        "  },\n"
        "});\n")}))
    assert e[("petal.ts::<module>", "petal.ts::register")] == "callback"
    assert e[("petal.ts::register", "petal.ts::init")] == "callback"
    assert e[("petal.ts::init", "petal.ts::createAction")] == "resolved"


def test_object_methods_not_handed_to_a_call_are_not_callbacks(tmp_path):
    e = edges(write(tmp_path, {"a.ts": "const api = { get() { return 1; } };\nexport default api;\n"}))
    assert e == {}


def test_functions_passed_by_name_and_jsx_handlers_are_callbacks(tmp_path):
    e = edges(write(tmp_path, {
        "server.js": "import express from 'express';\nfunction health(req, res) {}\n"
                     "const app = express();\napp.get('/health', health);\napp.listen(3000);\n",
        "Btn.tsx": "function save() {}\nexport function Btn() {\n  useEffect(load);\n  return <button onClick={save}>x</button>;\n}\n"
                   "function load() {}\n",
    }))
    assert e[("server.js::<module>", "server.js::health")] == "callback"
    assert e[("Btn.tsx::Btn", "Btn.tsx::save")] == "callback"
    assert e[("Btn.tsx::Btn", "Btn.tsx::load")] == "callback"


def test_values_and_library_functions_passed_along_give_no_edge(tmp_path):
    e = edges(write(tmp_path, {"a.ts": "import { log } from 'lib';\nexport function f(items) { g(items, log, console.log); }\nfunction g(...a) {}\n"}))
    assert e == {("a.ts::f", "a.ts::g"): "resolved"}


def test_lazy_loader_links_to_the_named_export(tmp_path):
    e = edges(write(tmp_path, {
        "index.tsx": "const card = make({ loader: async () => import('./Card').then(m => <m.Card />) });\n"
                     "const field = make({ field: () => import('./Picker').then(m => m.Picker) });\n",
        "Card.tsx": "export function Card() { return null; }\n",
        "Picker.tsx": "export function Picker() { return null; }\n",
    }))
    assert e[("index.tsx::<module>", "Card.tsx::Card")] == "resolved"
    assert e[("index.tsx::<module>", "Picker.tsx::Picker")] == "resolved"


def test_importing_a_module_runs_its_top_level_code(tmp_path):
    e = edges(write(tmp_path, {
        "index.tsx": "import App from './App';\nimport { helper } from './util';\nimport type { T } from './types';\nrender(App.createRoot());\n",
        "App.tsx": "import { navModule } from './nav';\nexport default createApp({ features: [navModule] });\n",
        "nav.ts": "import { Sidebar } from './Sidebar';\nexport const navModule = createModule({ extensions: [Sidebar] });\n",
        "Sidebar.tsx": "function Logo() { return null; }\nexport const Sidebar = make({ render: () => <Logo /> });\n",
        "util.ts": "export function helper() { return 1; }\n",
        "types.ts": "setup();\nexport type T = number;\n",
    }))
    assert e[("index.tsx::<module>", "App.tsx::<module>")] == "resolved"
    assert e[("App.tsx::<module>", "nav.ts::<module>")] == "resolved"
    assert e[("nav.ts::<module>", "Sidebar.tsx::<module>")] == "resolved"
    assert e[("Sidebar.tsx::<module>", "Sidebar.tsx::Logo")] == "resolved"
    assert ("index.tsx::<module>", "util.ts::<module>") not in e  # nothing runs at its top level
    assert ("index.tsx::<module>", "types.ts::<module>") not in e  # type-only import


# ---------- Go ----------
def test_go_handlers_passed_to_a_router_are_callbacks(tmp_path):
    e = edges(write(tmp_path, {
        "go.mod": GO_MOD,
        "main.go": "package main\nimport \"net/http\"\n"
                   "type Server struct{}\nfunc (s *Server) handleRuns(w http.ResponseWriter, r *http.Request) {}\n"
                   "func (s *Server) Routes(mux *http.ServeMux) {\n  mux.HandleFunc(\"/runs\", s.handleRuns)\n}\n"
                   "func index(w http.ResponseWriter, r *http.Request) {}\n"
                   "func main() {\n  http.HandleFunc(\"/\", index)\n  timeout := 3\n  wait(timeout)\n}\nfunc wait(n int) {}\n",
    }))
    assert e[("main.go::Server.Routes", "main.go::Server.handleRuns")] == "callback"
    assert e[("main.go::main", "main.go::index")] == "callback"
    assert e[("main.go::main", "main.go::wait")] == "resolved"


# ---------- Python ----------
def test_python_route_decorators_and_passed_functions_are_callbacks(tmp_path):
    e = edges(write(tmp_path, {"app.py": (
        "import threading\nfrom fastapi import FastAPI\napp = FastAPI()\n"
        "@app.get('/')\ndef root():\n    return 1\n"
        "def worker():\n    pass\n"
        "def start():\n    threading.Thread(target=worker).start()\n"
        "class A:\n    @staticmethod\n    def s():\n        pass\n    @property\n    def p(self):\n        return 1\n")}))
    assert e[("app.py::<module>", "app.py::root")] == "callback"
    assert e[("app.py::start", "app.py::worker")] == "callback"
    assert not any(dst.endswith(("A.s", "A.p")) for _, dst in e)


def test_python_import_runs_module_with_top_level_calls(tmp_path):
    e = edges(write(tmp_path, {
        "main.py": "import routes\nimport helpers\nif __name__ == '__main__':\n    pass\n",
        "routes.py": "from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/x')\ndef x():\n    pass\n",
        "helpers.py": "def h():\n    pass\n",
    }))
    assert e[("main.py::<module>", "routes.py::<module>")] == "resolved"
    assert e[("routes.py::<module>", "routes.py::x")] == "callback"
    assert ("main.py::<module>", "helpers.py::<module>") not in e


def test_module_whose_top_level_only_calls_libraries_is_not_linked(tmp_path):
    e = edges(write(tmp_path, {
        "page.tsx": "import { Nav } from './Nav';\nexport default function Page() { return <Nav />; }\n",
        "Nav.tsx": "import { cva } from 'cva';\nconst styles = cva('x');\nexport function Nav() { return null; }\n",
    }))
    assert ("page.tsx::<module>", "Nav.tsx::<module>") not in e
    assert e[("page.tsx::Page", "Nav.tsx::Nav")] == "resolved"


def test_python_stdlib_wrapping_decorators_are_not_registration(tmp_path):
    e = edges(write(tmp_path, {"m.py": (
        "import functools, contextlib, atexit\n"
        "@functools.cache\ndef a():\n    pass\n"
        "@functools.lru_cache()\ndef b():\n    pass\n"
        "@contextlib.contextmanager\ndef c():\n    yield\n"
        "@atexit.register\ndef d():\n    pass\n")}))
    assert ("m.py::<module>", "m.py::a") not in e
    assert ("m.py::<module>", "m.py::b") not in e
    assert ("m.py::<module>", "m.py::c") not in e
    assert e[("m.py::<module>", "m.py::d")] == "callback"  # atexit really registers it


def test_python_from_package_import_submodule_loads_the_submodule(tmp_path):
    e = edges(write(tmp_path, {
        "main.py": "from app import routes\nfrom app.sub import other\nif __name__ == '__main__':\n    pass\n",
        "app/__init__.py": "",
        "app/routes.py": "from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/x')\ndef x():\n    pass\n",
        "app/sub/__init__.py": "from . import other\n",
        "app/sub/other.py": "def helper():\n    pass\nhelper()\n",
    }))
    assert e[("main.py::<module>", "app/routes.py::<module>")] == "resolved"
    assert e[("app/sub/__init__.py::<module>", "app/sub/other.py::<module>")] == "resolved"
