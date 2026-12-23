"""Find source files and their language."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

LANG_BY_EXT = {
    ".py": "python",
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".go": "go",
}
SKIP_DIRS = {"node_modules", ".venv", "venv", "vendor", "dist", "build", ".git", ".next", "__pycache__", ".yarn"}
SKIP_NAME = re.compile(r"(^|/)\.pnp\.c?js$|\.min\.js$")
MAX_BYTES = 512 * 1024  # bigger source files are bundles or generated code


def _lang(path: str) -> str | None:
    if path.endswith(".d.ts"):
        return None
    return LANG_BY_EXT.get(os.path.splitext(path)[1])


def _git_files(repo: Path) -> list[str] | None:
    if not (repo / ".git").exists():
        return None
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "ls-files", "-co", "--exclude-standard"],
            capture_output=True, text=True, check=True, encoding="utf-8",
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return [p for p in out.splitlines() if p]


def _walk_files(repo: Path) -> list[str]:
    files = []
    for root, dirs, names in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            files.append(Path(root, n).relative_to(repo).as_posix())
    return files


def scan_files(repo: Path, langs: set[str] | None = None) -> list[tuple[str, str]]:
    """Sorted (posix relative path, language) for every source file in the repo."""
    repo = Path(repo)
    paths = _git_files(repo)
    if paths is None:
        paths = _walk_files(repo)
    result = []
    for p in paths:
        p = p.replace("\\", "/")
        if any(part in SKIP_DIRS for part in p.split("/")[:-1]):
            continue
        lang = _lang(p)
        if SKIP_NAME.search(p):
            continue
        if lang and (langs is None or lang in langs) and (repo / p).is_file() and (repo / p).stat().st_size <= MAX_BYTES:
            result.append((p, lang))
    return sorted(result)
