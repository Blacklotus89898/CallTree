"""Go: resolve obj.Method() through struct field, parameter and local types."""
from calltree.lang import load_facts
from calltree.resolve import build_graph

GO_MOD = "module ex.com/m\n"
STORE = ("package runs\n"
         "type Store struct{}\n"
         "func (s *Store) Get(id string) {}\n"
         "type Other struct{}\n"
         "func (o *Other) Get(id string) {}\n")


def write(root, files):
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return root


def edges(root):
    return {(e.src, e.dst): e.kind for e in build_graph(load_facts(root), root).edges}


def test_field_of_receiver_resolves_to_the_field_type(tmp_path):
    e = edges(write(tmp_path, {
        "go.mod": GO_MOD, "runs/store.go": STORE,
        "server/server.go": 'package server\nimport "ex.com/m/runs"\n'
                            "type Server struct {\n  store *runs.Store\n  other runs.Other\n}\n"
                            'func (s *Server) Handle() {\n  s.store.Get("a")\n  s.other.Get("b")\n}\n',
    }))
    assert e[("server/server.go::Server.Handle", "runs/store.go::Store.Get")] == "resolved"
    assert e[("server/server.go::Server.Handle", "runs/store.go::Other.Get")] == "resolved"


def test_parameter_and_local_types(tmp_path):
    e = edges(write(tmp_path, {
        "go.mod": GO_MOD, "runs/store.go": STORE,
        "use.go": 'package main\nimport "ex.com/m/runs"\n'
                  "func Use(st *runs.Store) {\n  st.Get(\"a\")\n  o := &runs.Other{}\n  o.Get(\"b\")\n"
                  "  var p runs.Other\n  p.Get(\"c\")\n}\n",
    }))
    assert e[("use.go::Use", "runs/store.go::Store.Get")] == "resolved"
    assert e[("use.go::Use", "runs/store.go::Other.Get")] == "resolved"
    assert not any(k == "guessed" or k == "ambiguous" for k in e.values())


def test_same_package_field_type_and_sibling_struct_file(tmp_path):
    e = edges(write(tmp_path, {
        "go.mod": GO_MOD,
        "p/types.go": "package p\ntype J struct{}\ntype S struct {\n  J *J\n}\n",
        "p/j.go": "package p\nfunc (j *J) Append() {}\n",
        "p/s.go": "package p\nfunc (s *S) Run() { s.J.Append() }\n",
    }))
    assert e == {("p/s.go::S.Run", "p/j.go::J.Append"): "resolved"}


def test_library_typed_field_is_external_not_a_guess(tmp_path):
    e = edges(write(tmp_path, {
        "go.mod": GO_MOD, "runs/store.go": STORE,
        "db.go": 'package main\nimport "gorm.io/gorm"\n'
                 "type Repo struct{ db *gorm.DB }\n"
                 "func (r *Repo) Get() { r.db.Get(\"x\") }\n",
    }))
    assert e == {("db.go::Repo.Get", "ext::gorm.io/gorm"): "external"}


def test_interface_typed_field_still_guesses(tmp_path):
    e = edges(write(tmp_path, {
        "go.mod": GO_MOD,
        "p/p.go": "package p\ntype Runner interface{ Run() }\ntype Impl struct{}\nfunc (i *Impl) Run() {}\n"
                  "type S struct{ r Runner }\nfunc (s *S) Go() { s.r.Run() }\n",
    }))
    assert e == {("p/p.go::S.Go", "p/p.go::Impl.Run"): "guessed"}


def test_builtin_typed_values_get_no_edge(tmp_path):
    e = edges(write(tmp_path, {
        "go.mod": GO_MOD, "runs/store.go": STORE,
        "x.go": "package main\nfunc F(name string, ids []string) { name.Get(); ids.Get() }\n",
    }))
    assert e == {}


AB = "package main\ntype A struct{}\nfunc (a A) Get() {}\ntype B struct{}\nfunc (b B) Get() {}\n"


def test_shadowed_name_is_not_typed_function_wide(tmp_path):
    e = edges(write(tmp_path, {"go.mod": GO_MOD, "ab.go": AB,
                               "f.go": "package main\nfunc F(x A) {\n  x.Get()\n  {\n    x := B{}\n    x.Get()\n  }\n}\n"}))
    assert ("f.go::F", "ab.go::B.Get") not in e or e[("f.go::F", "ab.go::B.Get")] != "resolved"
    assert e.get(("f.go::F", "ab.go::A.Get")) != "resolved" or e.get(("f.go::F", "ab.go::B.Get")) != "resolved"
    assert all(k != "resolved" for k in e.values())  # name has two types: fall back to guessing


def test_untyped_redeclaration_also_blocks_typing(tmp_path):
    e = edges(write(tmp_path, {"go.mod": GO_MOD, "ab.go": AB,
                               "f.go": "package main\nfunc g() B { return B{} }\n"
                                       "func F(x A) {\n  for _, x := range []B{} { x.Get() }\n  y := g()\n  y.Get()\n}\n"}))
    assert e.get(("f.go::F", "ab.go::A.Get")) != "resolved"


def test_multi_var_declaration_pairs_names_with_values(tmp_path):
    e = edges(write(tmp_path, {"go.mod": GO_MOD, "ab.go": AB,
                               "f.go": "package main\nfunc F() {\n  var a, b = A{}, B{}\n  a.Get()\n  b.Get()\n}\n"}))
    assert e[("f.go::F", "ab.go::A.Get")] == "resolved"
    assert e[("f.go::F", "ab.go::B.Get")] == "resolved"
