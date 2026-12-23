"""Per-language extractors: source bytes -> FileFacts."""
from __future__ import annotations

import tree_sitter as ts
import tree_sitter_go
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript

from ..model import FileFacts

LANGUAGES = {
    "python": ts.Language(tree_sitter_python.language()),
    "typescript": ts.Language(tree_sitter_typescript.language_typescript()),
    "tsx": ts.Language(tree_sitter_typescript.language_tsx()),
    "javascript": ts.Language(tree_sitter_javascript.language()),
    "go": ts.Language(tree_sitter_go.language()),
}
PARSERS = {name: ts.Parser(lang) for name, lang in LANGUAGES.items()}


def text(node: ts.Node | None) -> str:
    return node.text.decode("utf-8", errors="replace") if node is not None and node.text is not None else ""


def parse(lang: str, source: bytes) -> tuple[ts.Tree, bool]:
    """Parse; the flag is True when the file has syntax errors or is not valid UTF-8."""
    tree = PARSERS[lang].parse(source)
    try:
        source.decode("utf-8")
        bad_bytes = False
    except UnicodeDecodeError:
        bad_bytes = True
    return tree, tree.root_node.has_error or bad_bytes


def extract(path: str, lang: str, source: bytes) -> FileFacts:
    if lang == "python":
        from .python import extract_python as fn
    elif lang in ("typescript", "tsx", "javascript"):
        from .ecmascript import extract_ecmascript as fn
    elif lang == "go":
        from .golang import extract_go as fn
    else:
        raise ValueError(f"unsupported language: {lang}")
    return fn(path, lang, source)


def load_facts(repo, langs: set[str] | None = None) -> list[FileFacts]:
    """Scan the repo and extract facts from every source file."""
    from pathlib import Path

    from ..scan import scan_files

    repo = Path(repo)
    return [extract(rel, lang, (repo / rel).read_bytes()) for rel, lang in scan_files(repo, langs)]
