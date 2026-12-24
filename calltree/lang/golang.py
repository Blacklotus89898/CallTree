"""Go: functions, methods (receiver type as class), calls, imports, package."""
from __future__ import annotations

import re

import tree_sitter as ts

from ..model import MODULE, CallSite, Definition, FileFacts, Import, def_id
from . import parse, text


def _receiver(node: ts.Node) -> tuple[str | None, str | None]:
    """(type name without * or generics, receiver variable) for a method_declaration."""
    params = node.child_by_field_name("receiver")
    decl = next((c for c in params.named_children if c.type == "parameter_declaration"), None) if params else None
    if decl is None:
        return None, None
    var = text(decl.child_by_field_name("name")) or None
    typ = text(decl.child_by_field_name("type")).lstrip("*").split("[")[0].strip()
    return typ or None, var


def _type_name(node: ts.Node | None) -> str | None:
    """Named type a value of this type has methods on: runs.Store for *runs.Store, "[]" for slices, maps, funcs."""
    if node is None:
        return None
    while node.type in ("pointer_type", "parenthesized_type"):
        node = next((c for c in node.named_children), None)
        if node is None:
            return None
    if node.type in ("slice_type", "array_type", "map_type", "channel_type", "function_type"):
        return "[]"  # built-in kind: no methods from the repo
    if node.type == "generic_type":
        node = node.child_by_field_name("type")
    if node is not None and node.type in ("type_identifier", "qualified_type"):
        return text(node)
    return None


def _literal_type(node: ts.Node | None) -> str | None:
    """Type of &T{...} or T{...}."""
    if node is not None and node.type == "unary_expression" and text(node.child_by_field_name("operator")) == "&":
        node = node.child_by_field_name("operand")
    if node is not None and node.type == "composite_literal":
        return _type_name(node.child_by_field_name("type"))
    return None


UNKNOWN = "?"  # a name declared more than once with different or unknown types: never typed


def _bind(types: dict[str, str], name: str, vtype: str | None) -> None:
    """Record a declaration. Types are per function, so a second declaration of a name that
    disagrees (shadowing, x := f()) makes the name unknown rather than retyping every use."""
    if name == "_":
        return
    new = vtype or UNKNOWN
    types[name] = new if types.get(name, new) == new else UNKNOWN


def _bind_params(types: dict[str, str], params: ts.Node | None) -> None:
    for pd in (params.named_children if params is not None else []):
        if pd.type in ("parameter_declaration", "variadic_parameter_declaration"):
            ptype = _type_name(pd.child_by_field_name("type")) if pd.type == "parameter_declaration" else "[]"
            for n in pd.children_by_field_name("name"):
                _bind(types, text(n), ptype)


def _default_local(mod: str) -> str:
    """Package name Go binds for an import path: chi for .../chi/v5, yaml for gopkg.in/yaml.v3."""
    parts = mod.split("/")
    last = parts[-1]
    if re.fullmatch(r"v\d+", last) and len(parts) > 1:
        last = parts[-2]
    return re.sub(r"\.v\d+$", "", last)


def extract_go(path: str, lang: str, source: bytes) -> FileFacts:
    tree, errors = parse(lang, source)
    facts = FileFacts(path=path, lang=lang, errors=errors)
    module_id = def_id(path, MODULE)

    def walk(node: ts.Node, caller: str) -> None:
        t = node.type
        if t == "package_clause":
            ident = next((c for c in node.named_children if c.type == "package_identifier"), None)
            facts.package = text(ident)
            return
        if t == "import_spec":
            mod = text(node.child_by_field_name("path")).strip('"`')
            alias = node.child_by_field_name("name")
            local = text(alias) if alias is not None else _default_local(mod)
            facts.imports.append(Import(path, local, mod, None))
            return
        if t == "type_spec":
            name, typ = text(node.child_by_field_name("name")), node.child_by_field_name("type")
            if typ is not None and typ.type == "struct_type":
                fields: dict[str, str] = {}
                for fd in (n for n in typ.named_children[0].named_children if n.type == "field_declaration") \
                        if typ.named_children else []:
                    ftype = _type_name(fd.child_by_field_name("type"))
                    names = [text(n) for n in fd.children_by_field_name("name")]
                    for n in names or ([ftype.split(".")[-1]] if ftype else []):  # embedded field: named by type
                        if ftype:
                            fields[n] = ftype
                facts.field_types[name] = fields
            elif typ is not None and typ.type == "interface_type":
                facts.interfaces.add(name)
            return
        if t in ("function_declaration", "method_declaration"):
            name = text(node.child_by_field_name("name"))
            cls, var = _receiver(node) if t == "method_declaration" else (None, None)
            did = def_id(path, name, cls)
            facts.defs.append(Definition(did, name, cls, path, node.start_point[0] + 1, lang))
            types = facts.var_types.setdefault(did, {})
            if var:
                facts.receivers[did] = var
                _bind(types, var, cls)
            _bind_params(types, node.child_by_field_name("parameters"))
            body = node.child_by_field_name("body")
            if body is not None:
                walk(body, did)
            return
        if caller != module_id:
            types = facts.var_types.setdefault(caller, {})
            if t == "var_spec":  # var p runs.Other / var a, b = A{}, B{}
                names = [text(n) for n in node.children_by_field_name("name")]
                vtype = _type_name(node.child_by_field_name("type"))
                vals = node.child_by_field_name("value")
                values = vals.named_children if vals is not None else []
                for i, n in enumerate(names):
                    _bind(types, n, vtype or (_literal_type(values[i]) if len(values) == len(names) else None))
            elif t in ("short_var_declaration", "range_clause"):  # o := &runs.Other{} / for k, v := range
                left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
                lhs = [n for n in (left.named_children if left is not None else []) if n.type == "identifier"]
                values = right.named_children if right is not None and t == "short_var_declaration" else []
                for i, n in enumerate(lhs):
                    _bind(types, text(n), _literal_type(values[i]) if len(values) == len(lhs) else None)
            elif t == "func_literal":  # closure parameters share the enclosing function's names
                _bind_params(types, node.child_by_field_name("parameters"))
            elif t in ("type_switch_statement", "receive_statement"):  # switch v := x.(type), v := <-ch
                for n in node.children_by_field_name("alias") or node.children_by_field_name("left"):
                    for ident in ([n] if n.type == "identifier" else n.named_children):
                        if ident.type == "identifier":
                            _bind(types, text(ident), None)
        if t == "call_expression":
            fn = node.child_by_field_name("function")
            line = node.start_point[0] + 1
            if fn is not None and fn.type == "identifier":
                facts.calls.append(CallSite(caller, text(fn), None, "plain", line))
            elif fn is not None and fn.type == "selector_expression":
                facts.calls.append(CallSite(caller, text(fn.child_by_field_name("field")),
                                            text(fn.child_by_field_name("operand")), "member", line))
            args = node.child_by_field_name("arguments")
            for a in (args.named_children if args is not None else []):
                if a.type == "identifier":  # http.HandleFunc("/", index)
                    facts.calls.append(CallSite(caller, text(a), None, "callback", line))
                elif a.type == "selector_expression":  # mux.HandleFunc("/x", s.handleX)
                    facts.calls.append(CallSite(caller, text(a.child_by_field_name("field")),
                                                text(a.child_by_field_name("operand")), "callback", line))
        for ch in node.named_children:
            walk(ch, caller)

    walk(tree.root_node, module_id)
    return facts
