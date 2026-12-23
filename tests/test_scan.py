import subprocess
from pathlib import Path

from calltree.scan import scan_files


def make_repo(root: Path) -> Path:
    for rel in ["a.py", "web/b.tsx", "web/c.d.ts", "node_modules/x.js", "cmd/main.go", "README.md"]:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n")
    return root


def test_scan_picks_languages(tmp_path):
    repo = make_repo(tmp_path)
    assert scan_files(repo) == [("a.py", "python"), ("cmd/main.go", "go"), ("web/b.tsx", "tsx")]


def test_scan_lang_filter(tmp_path):
    repo = make_repo(tmp_path)
    assert scan_files(repo, {"go"}) == [("cmd/main.go", "go")]


def test_scan_uses_git_ls_files(tmp_path):
    (tmp_path / "a.py").write_text("x\n")
    (tmp_path / "b.py").write_text("x\n")
    (tmp_path / ".gitignore").write_text("b.py\n")
    git = ["git", "-C", str(tmp_path), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "a.py", ".gitignore"], check=True)
    subprocess.run(git + ["commit", "-qm", "init"], check=True)
    assert scan_files(tmp_path) == [("a.py", "python")]


def test_paths_are_posix(tmp_path):
    repo = make_repo(tmp_path)
    assert all("\\" not in p for p, _ in scan_files(repo))
