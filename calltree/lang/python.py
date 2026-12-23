"""Python: functions, methods, calls, imports, bases, __main__ guard."""
from __future__ import annotations

import tree_sitter as ts

from ..model import MODULE, CallSite, Definition, FileFacts, Import, def_id
from . import parse, text

SELF_NAMES = {"self", "cls"}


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
        elif t == "import_statement":
            for ch in node.named_children:
                if ch.type == "aliased_import":
                    mod = text(ch.child_by_field_name("name"))
                    facts.imports.append(Import(path, text(ch.child_by_field_name("alias")), mod, None))
                elif ch.type == "dotted_name":  # import a.b binds the name a
                    facts.imports.append(Import(path, text(ch).split(".")[0], text(ch), None))
            return
        elif t == "import_from_statement":
            mod = text(node.child_by_field_name("module_name"))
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
