"""TypeScript, TSX and JavaScript (incl. JSX): one walker for three grammars."""
from __future__ import annotations

import tree_sitter as ts

from ..model import MODULE, CallSite, Definition, FileFacts, Import, def_id
from . import parse, text

FUNC_VALUES = {"arrow_function", "function_expression", "function", "generator_function"}
WRAPPERS = {"memo", "forwardRef", "React.memo", "React.forwardRef", "observer"}
LAZY = {"dynamic", "lazy", "React.lazy", "loadable"}
JSX_TAGS = {"jsx_opening_element", "jsx_self_closing_element"}


def _strip_quotes(s: str) -> str:
    return s[1:-1] if len(s) >= 2 and s[0] in "'\"`" else s


def _bases(node: ts.Node) -> list[str]:
    for ch in node.named_children:
        if ch.type == "class_heritage":
            ext = next((c for c in ch.named_children if c.type == "extends_clause"), ch)
            return [text(c) for c in ext.named_children if c.type in ("identifier", "member_expression")][:1]
    return []


def _first_arg(call: ts.Node) -> ts.Node | None:
    args = call.child_by_field_name("arguments")
    return args.named_children[0] if args is not None and args.named_children else None


def _lazy_import(node: ts.Node) -> tuple[str, str] | None:
    """(module spec, export name) loaded by the first import("x") inside node.

    import("x") gives the default export; import("x").then(m => m.Named) gives Named.
    Any other .then(...) is not understood, so None.
    """
    stack = [node]
    while stack:
        n = stack.pop()
        if n.type == "call_expression" and (f := n.child_by_field_name("function")) is not None and f.type == "import":
            arg = _first_arg(n)
            if arg is None or arg.type not in ("string", "template_string"):
                return None
            mod, parent = _strip_quotes(text(arg)), n.parent
            if parent is None or parent.type != "member_expression":
                return mod, "default"
            if text(parent.child_by_field_name("property")) != "then" or parent.parent is None:
                return None
            fn = _first_arg(parent.parent)
            body = fn.child_by_field_name("body") if fn is not None and fn.type == "arrow_function" else None
            if body is not None and body.type == "member_expression":
                return mod, text(body.child_by_field_name("property"))
            return None
        stack.extend(reversed(n.named_children))
    return None


def _is_default(node: ts.Node) -> bool:
    return any(c.type == "default" for c in node.children)


def extract_ecmascript(path: str, lang: str, source: bytes) -> FileFacts:
    tree, errors = parse(lang, source)
    facts = FileFacts(path=path, lang=lang, errors=errors)
    module_id = def_id(path, MODULE)

    def add_def(name: str, cls: str | None, node: ts.Node, prefix: str) -> str:
        qual = f"{prefix}{name}"
        did = def_id(path, qual, cls)
        facts.defs.append(Definition(did, name, cls, path, node.start_point[0] + 1, lang))
        return did

    def walk_children(node: ts.Node, cls, caller, prefix) -> None:
        for ch in node.named_children:
            walk(ch, cls, caller, prefix)

    def in_def(node: ts.Node, did: str, qual_prefix: str) -> None:
        walk_children(node, None, did, qual_prefix)

    def walk(node: ts.Node, cls: str | None, caller: str, prefix: str) -> None:
        t = node.type
        line = node.start_point[0] + 1
        if t in ("class_declaration", "class", "abstract_class_declaration"):
            name = text(node.child_by_field_name("name")) or "default"
            facts.bases[name] = _bases(node)
            body = node.child_by_field_name("body")
            if body is not None:
                walk_children(body, name, caller, "")
            return
        if t in ("function_declaration", "generator_function_declaration"):
            name = text(node.child_by_field_name("name")) or "default"
            did = add_def(name, cls, node, prefix)
            in_def(node, did, f"{prefix}{name}.")
            return
        if t == "method_definition" or (t in ("public_field_definition", "field_definition")
                                         and (v := node.child_by_field_name("value")) is not None
                                         and v.type in FUNC_VALUES):
            name = text(node.child_by_field_name("name") or node.child_by_field_name("property"))
            did = add_def(name, cls, node, "")
            in_def(node, did, f"{cls}.{name}." if cls else f"{name}.")
            return
        if t == "variable_declarator":
            value = node.child_by_field_name("value")
            if value is not None and value.type in FUNC_VALUES:
                name = text(node.child_by_field_name("name"))
                did = add_def(name, cls, node, prefix)
                in_def(value, did, f"{prefix}{name}.")
                return
            if value is not None and value.type == "call_expression":
                callee = text(value.child_by_field_name("function"))
                arg = _first_arg(value)
                name = text(node.child_by_field_name("name"))
                if callee in WRAPPERS and arg is not None and arg.type in FUNC_VALUES:  # memo(() => ...)
                    did = add_def(name, cls, node, prefix)
                    in_def(arg, did, f"{prefix}{name}.")
                    return
                if callee in LAZY and arg is not None and caller == module_id and cls is None:
                    if (lazy := _lazy_import(arg)) is not None:  # dynamic(() => import("x")) at file level
                        facts.imports.append(Import(path, name, lazy[0], lazy[1]))
                    return
        if t == "export_statement" and node.child_by_field_name("source") is not None:
            mod = _strip_quotes(text(node.child_by_field_name("source")))
            clause = next((c for c in node.named_children if c.type == "export_clause"), None)
            if clause is None:  # export * from "x"
                facts.imports.append(Import(path, f"*{mod}", mod, "*"))
            else:
                for spec in (s for s in clause.named_children if s.type == "export_specifier"):
                    name = text(spec.child_by_field_name("name"))
                    alias = spec.child_by_field_name("alias")
                    facts.imports.append(Import(path, text(alias) if alias else name, mod, name))
            return
        if t == "export_statement" and _is_default(node):
            target = node.child_by_field_name("declaration") or node.child_by_field_name("value")
            if target is not None and target.type == "call_expression" and \
                    text(target.child_by_field_name("function")) in WRAPPERS:  # export default memo(X)
                target = _first_arg(target)
            if target is not None:
                named = target.child_by_field_name("name") if target.type not in ("identifier",) else target
                if target.type == "identifier":
                    facts.default_export = text(target)
                elif target.type in FUNC_VALUES or target.type.endswith(("function_declaration", "class_declaration", "class")):
                    facts.default_export = text(named) if named is not None and text(named) else "default"
        if t == "export_statement" and node.child_by_field_name("source") is None:
            clause = next((c for c in node.named_children if c.type == "export_clause"), None)
            for spec in (clause.named_children if clause is not None else []):
                alias = spec.child_by_field_name("alias")
                if spec.type == "export_specifier" and alias is not None and text(alias) == "default":
                    facts.default_export = text(spec.child_by_field_name("name"))  # export { X as default }
        if t == "export_statement":
            # `export default function () {}` without a name
            decl = node.child_by_field_name("declaration") or node.child_by_field_name("value")
            if decl is not None and decl.type == "call_expression" and text(decl.child_by_field_name("function")) in WRAPPERS:
                decl = _first_arg(decl)
            if decl is not None and decl.type in FUNC_VALUES and not text(decl.child_by_field_name("name")):
                did = add_def("default", cls, decl, prefix)
                in_def(decl, did, "default.")
                return
        if t == "call_expression":
            fn = node.child_by_field_name("function")
            if fn is not None and fn.type == "import":  # import("./x"): loads and runs that module
                arg = _first_arg(node)
                if arg is not None and arg.type == "string":
                    facts.calls.append(CallSite(caller, _strip_quotes(text(arg)), None, "import", line))
            elif fn is not None and fn.type == "identifier":
                facts.calls.append(CallSite(caller, text(fn), None, "plain", line))
            elif fn is not None and fn.type == "member_expression":
                obj, prop = fn.child_by_field_name("object"), text(fn.child_by_field_name("property"))
                if obj is not None and obj.type == "this":
                    facts.calls.append(CallSite(caller, prop, None, "self", line))
                else:
                    facts.calls.append(CallSite(caller, prop, text(obj), "member", line))
        elif t == "new_expression":
            ctor = node.child_by_field_name("constructor")
            if ctor is not None and ctor.type == "identifier":
                facts.calls.append(CallSite(caller, text(ctor), None, "plain", line))
        elif t in JSX_TAGS:
            tag = node.child_by_field_name("name")
            if tag is not None and tag.type == "identifier" and text(tag)[:1].isupper():
                facts.calls.append(CallSite(caller, text(tag), None, "plain", line))
            elif tag is not None and tag.type in ("member_expression", "nested_identifier"):
                full = text(tag)
                obj, _, prop = full.rpartition(".")
                facts.calls.append(CallSite(caller, prop, obj, "member", line))
        elif t == "import_statement":
            mod = _strip_quotes(text(node.child_by_field_name("source")))
            for clause in (c for c in node.named_children if c.type == "import_clause"):
                for part in clause.named_children:
                    if part.type == "identifier":
                        facts.imports.append(Import(path, text(part), mod, "default"))
                    elif part.type == "namespace_import":
                        ident = next((c for c in part.named_children if c.type == "identifier"), None)
                        facts.imports.append(Import(path, text(ident), mod, None))
                    elif part.type == "named_imports":
                        for spec in (s for s in part.named_children if s.type == "import_specifier"):
                            name = text(spec.child_by_field_name("name"))
                            alias = spec.child_by_field_name("alias")
                            facts.imports.append(Import(path, text(alias) if alias else name, mod, name))
            return
        walk_children(node, cls, caller, prefix)

    walk(tree.root_node, None, module_id, "")
    return facts
