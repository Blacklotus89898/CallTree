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
        if t in ("function_declaration", "method_declaration"):
            name = text(node.child_by_field_name("name"))
            cls, var = _receiver(node) if t == "method_declaration" else (None, None)
            did = def_id(path, name, cls)
            facts.defs.append(Definition(did, name, cls, path, node.start_point[0] + 1, lang))
            if var:
                facts.receivers[did] = var
            body = node.child_by_field_name("body")
            if body is not None:
                walk(body, did)
            return
        if t == "call_expression":
            fn = node.child_by_field_name("function")
            line = node.start_point[0] + 1
            if fn is not None and fn.type == "identifier":
                facts.calls.append(CallSite(caller, text(fn), None, "plain", line))
            elif fn is not None and fn.type == "selector_expression":
                facts.calls.append(CallSite(caller, text(fn.child_by_field_name("field")),
                                            text(fn.child_by_field_name("operand")), "member", line))
        for ch in node.named_children:
            walk(ch, caller)

    walk(tree.root_node, module_id)
    return facts
