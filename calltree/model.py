"""Data shared by all stages: facts per file, then the resolved graph."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

# plain f(), self this.f(), member obj.f(); import import("x") (receiver = export name, if known);
# load: a static import, which runs that module's top-level code; callback: a function handed over
# by reference (f, obj.f, this.f) for something else to call; defref: name is the id of a function
# defined right where it is handed over (object method in call args, decorated function).
CallKind = Literal["plain", "self", "member", "import", "load", "callback", "defref"]
EdgeKind = Literal["resolved", "callback", "guessed", "ambiguous", "unresolved", "external"]
MODULE = "<module>"


@dataclass(frozen=True)
class Definition:
    id: str  # "<posix path>::<Class.>name"
    name: str
    cls: str | None
    file: str
    line: int
    lang: str


@dataclass(frozen=True)
class CallSite:
    caller: str  # Definition id, or "<path>::<module>"
    name: str
    receiver: str | None  # "obj" in obj.f(); None for plain/self
    kind: CallKind
    line: int


@dataclass(frozen=True)
class Import:
    file: str
    local: str  # name bound in the importing file
    module: str  # module spec as written
    name: str | None  # imported member; None = whole module; "default" = TS default import


@dataclass
class FileFacts:
    path: str
    lang: str
    defs: list[Definition] = field(default_factory=list)
    calls: list[CallSite] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    bases: dict[str, list[str]] = field(default_factory=dict)  # class -> base class names
    has_main_guard: bool = False
    package: str | None = None  # Go package name
    errors: bool = False  # tree-sitter reported syntax errors or bytes were not UTF-8
    receivers: dict[str, str] = field(default_factory=dict)  # Go method def id -> receiver var
    default_export: str | None = None
    field_types: dict[str, dict[str, str]] = field(default_factory=dict)  # Go: struct -> field -> type
    interfaces: set[str] = field(default_factory=set)  # Go: interface type names
    var_types: dict[str, dict[str, str]] = field(default_factory=dict)  # Go: def id -> variable -> type  # TS/JS: name of the def exported as default ("default" if anonymous)


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str  # Definition id, or synthetic "?::name" / "ext::<package>"
    kind: EdgeKind


@dataclass
class Graph:
    defs: dict[str, Definition]
    edges: list[Edge]
    files: dict[str, FileFacts]


def def_id(path: str, name: str, cls: str | None = None) -> str:
    return f"{path}::{cls}.{name}" if cls else f"{path}::{name}"
