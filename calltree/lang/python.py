"""Python: functions, methods, calls, imports, bases, __main__ guard."""
from __future__ import annotations

import tree_sitter as ts

from ..model import MODULE, CallSite, Definition, FileFacts, Import, def_id
from . import parse, text

SELF_NAMES = {"self", "cls"}


def _ref(node: ts.Node | None) -> tuple[str, str | None] | None:
    """(name, receiver) for a function handed over by reference: f, obj.f, self.f."""
    if node is not None and node.type == "keyword_argument":
        node = node.child_by_field_name("value")
    if node is None:
        return None
    if node.type == "identifier":
        return text(node), None
    if node.type == "attribute" and (obj := node.child_by_field_name("object")) is not None \
            and obj.type in ("identifier", "attribute"):
        return text(node.child_by_field_name("attribute")), text(obj)
    return None


def _registers(decorator: ts.Node) -> bool:
    """@app.get("/"), @router.post(...), @celery.task: a framework registers the function.
    Plain decorators (@staticmethod, @cache, @wraps(f)) only wrap it."""
    expr = next(iter(decorator.named_children), None)
    if expr is not None and expr.type == "call":
        expr = expr.child_by_field_name("function")
    return expr is not None and expr.type == "attribute"


def extract_python(path: str, lang: str, source: bytes) -> FileFacts:
    tree, errors = parse(lang, source)
    facts = FileFacts(path=path, lang=lang, errors=errors)
    module_id = def_id(path, MODULE)

    def walk(node: ts.Node, cls: str | None, caller: str, prefix: str) -> None:
        t = node.type
        if t == "class_definition":
            name = text(node.child_by_field_name("name"))
            sup = node.child_by_field_name("superclasses")
            if sup is not None:
                facts.bases[name] = [text(a) for a in sup.named_children if a.type in ("identifier", "attribute")]
            body = node.child_by_field_name("body")
            if body is not None:
                for ch in body.named_children:
                    walk(ch, name, caller, "")
            return
        if t == "decorated_definition" and cls is None:
            fn = node.child_by_field_name("definition")
            if fn is not None and fn.type == "function_definition" and \
                    any(_registers(d) for d in node.named_children if d.type == "decorator"):
                did = def_id(path, f"{prefix}{text(fn.child_by_field_name('name'))}", None)
                facts.calls.append(CallSite(caller, did, None, "defref", node.start_point[0] + 1))
        if t == "function_definition":
            name = text(node.child_by_field_name("name"))
            qual = f"{prefix}{name}"
            did = def_id(path, qual, cls)
            facts.defs.append(Definition(did, name, cls, path, node.start_point[0] + 1, lang))
            body = node.child_by_field_name("body")
            if body is not None:
                for ch in body.named_children:
                    walk(ch, None, did, f"{qual}." if cls is None else f"{cls}.{qual}.")
            return
        if t == "call":
            fn = node.child_by_field_name("function")
            line = node.start_point[0] + 1
            if fn is not None and fn.type == "identifier":
                facts.calls.append(CallSite(caller, text(fn), None, "plain", line))
            elif fn is not None and fn.type == "attribute":
                obj, attr = fn.child_by_field_name("object"), text(fn.child_by_field_name("attribute"))
                if obj is not None and obj.type == "identifier" and text(obj) in SELF_NAMES:
                    facts.calls.append(CallSite(caller, attr, None, "self", line))
                else:
                    facts.calls.append(CallSite(caller, attr, text(obj), "member", line))
            args = node.child_by_field_name("arguments")
            for a in (args.named_children if args is not None and args.type == "argument_list" else []):
                if (ref := _ref(a)) is not None:  # Thread(target=worker), map(f, xs), app.add_url_rule(view_func=v)
                    facts.calls.append(CallSite(caller, ref[0], ref[1], "callback", line))
        elif t == "import_statement":
            for ch in node.named_children:
                mod = text(ch.child_by_field_name("name")) if ch.type == "aliased_import" else text(ch)
                facts.calls.append(CallSite(caller, mod, None, "load", node.start_point[0] + 1))
                if ch.type == "aliased_import":
                    mod = text(ch.child_by_field_name("name"))
                    facts.imports.append(Import(path, text(ch.child_by_field_name("alias")), mod, None))
                elif ch.type == "dotted_name":  # import a.b binds the name a
                    facts.imports.append(Import(path, text(ch).split(".")[0], text(ch), None))
            return
        elif t == "import_from_statement":
            mod = text(node.child_by_field_name("module_name"))
            facts.calls.append(CallSite(caller, mod, None, "load", node.start_point[0] + 1))
            for ch in node.children_by_field_name("name"):
                if ch.type == "aliased_import":
                    facts.imports.append(Import(path, text(ch.child_by_field_name("alias")), mod,
                                                text(ch.child_by_field_name("name"))))
                else:
                    facts.imports.append(Import(path, text(ch), mod, text(ch)))
            return
        elif t == "if_statement" and caller == module_id:
            cond = text(node.child_by_field_name("condition"))
            if "__name__" in cond and "__main__" in cond:
                facts.has_main_guard = True
        for ch in node.named_children:
            walk(ch, cls, caller, prefix)

    walk(tree.root_node, None, module_id, "")
    return facts
