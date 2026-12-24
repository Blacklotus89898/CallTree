from pathlib import Path

from calltree.render import MANIFEST, _clean_previous


def _manifest(out: Path, *lines: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / MANIFEST).write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_manifest_reads_old_bare_names(tmp_path):
    out = tmp_path / "o"
    _manifest(out, "old.mmd")
    (out / "old.mmd").write_text("x")
    _clean_previous(out)
    assert not (out / "old.mmd").exists()


def test_manifest_never_leaves_out(tmp_path):
    out = tmp_path / "o"
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    _manifest(out, "../victim.txt", str(victim), "kb/../../victim.txt")
    _clean_previous(out)
    assert victim.exists()


def test_manifest_removes_nested_and_empty_dirs(tmp_path):
    out = tmp_path / "o"
    (out / "kb" / "a").mkdir(parents=True)
    (out / "kb" / "a" / "b.py.md").write_text("x")
    _manifest(out, "kb/a/b.py.md")
    _clean_previous(out)
    assert not (out / "kb" / "a").exists()


# --- --kb pages -------------------------------------------------------------
import shutil  # noqa: E402

from calltree.cli import main  # noqa: E402
from calltree.kb import write_kb  # noqa: E402
from calltree.model import Definition, Edge, Graph  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
SNAP = Path(__file__).parent / "snapshots"
HEAD = "---\ngenerated_by: calltree\n---\n"


def _read(p: Path) -> str:
    return p.read_bytes().decode("utf-8")


def test_kb_snapshot_py_app(tmp_path):
    assert main([str(FIX / "py_app"), "--kb", "--repo-name", "Demo", "--out", str(tmp_path)]) == 0
    assert _read(tmp_path / "kb" / "svc" / "core.py.md") == _read(SNAP / "kb_py_app_svc_core.py.md")


def test_kb_index_and_cross_file_calls(tmp_path):
    assert main([str(FIX / "py_app"), "--kb", "--repo-name", "Demo", "--out", str(tmp_path)]) == 0
    page = _read(tmp_path / "kb" / "main.py.md")
    assert "- Calls: `helper` (svc/core.py:18)" in page
    assert "- Guessed: `Engine.start`? (svc/core.py:10)" in page
    index = _read(tmp_path / "kb" / "INDEX.md")
    assert index.startswith(HEAD + "# Demo · code map\n")
    assert "2 files, 5 functions, 7 calls" in index
    assert ".calltree-manifest" not in index


def test_kb_is_deterministic(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for o in (a, b):
        assert main([str(FIX / "py_app"), "--kb", "--out", str(o)]) == 0
    pages = sorted(p.relative_to(a) for p in (a / "kb").rglob("*.md"))
    assert pages and all((a / p).read_bytes() == (b / p).read_bytes() for p in pages)


def test_kb_off_by_default(tmp_path):
    assert main([str(FIX / "py_app"), "--out", str(tmp_path)]) == 0
    assert not (tmp_path / "kb").exists()


def test_kb_caps_callers(tmp_path):
    target = Definition("t.py::f", "f", None, "t.py", 1, "python")
    defs = {target.id: target}
    edges = []
    for i in range(60):
        d = Definition(f"c.py::g{i:02d}", f"g{i:02d}", None, "c.py", i + 1, "python")
        defs[d.id] = d
        edges.append(Edge(d.id, target.id, "resolved"))
    write_kb(Graph(defs, edges, {}), tmp_path, "Demo", [])
    page = _read(tmp_path / "kb" / "t.py.md")
    line = next(ln for ln in page.splitlines() if ln.startswith("- Called by:"))
    assert line.count("`g") == 50 and line.endswith("… and 10 more")


def test_kb_odd_paths(tmp_path):
    repo = tmp_path / "repo" / "my dir"
    repo.mkdir(parents=True)
    (repo / "a#b é.py").write_text('def f():\n    g()\n\n\ndef g():\n    pass\n\n\nif __name__ == "__main__":\n    f()\n',
                                   encoding="utf-8")
    out = tmp_path / "o"
    assert main([str(tmp_path / "repo"), "--kb", "--out", str(out)]) == 0
    page = _read(out / "kb" / "my dir" / "a#b é.py.md")
    assert "## g\n" in page and "- Called by: `f`" in page


def test_kb_rerun_drops_deleted_file(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIX / "py_app", repo)
    out = tmp_path / "o"
    assert main([str(repo), "--kb", "--out", str(out)]) == 0
    assert (out / "kb" / "svc" / "core.py.md").is_file()
    shutil.rmtree(repo / "svc")
    assert main([str(repo), "--kb", "--out", str(out)]) == 0
    assert not (out / "kb" / "svc").exists()


def test_kb_go_and_ts(tmp_path):
    for fx in ("go_app", "ts_app"):
        out = tmp_path / fx
        assert main([str(FIX / fx), "--kb", "--out", str(out)]) == 0
        pages = list((out / "kb").rglob("*.md"))
        assert pages and all(_read(p).startswith(HEAD) for p in pages)
    assert "## Store.Save\n" in _read(tmp_path / "go_app" / "kb" / "internal" / "store" / "store.go.md")


def test_kb_tests_line(tmp_path):
    a = Definition("a.py::f", "f", None, "a.py", 1, "python")
    t = Definition("tests/test_a.py::test_f", "test_f", None, "tests/test_a.py", 3, "python")
    write_kb(Graph({a.id: a, t.id: t}, [Edge(t.id, a.id, "resolved")], {}), tmp_path, "Demo", [])
    page = _read(tmp_path / "kb" / "a.py.md")
    assert "- Tests: `test_f` (tests/test_a.py:3)" in page and "Called by" not in page


def test_manifest_cleanup_never_follows_a_symlinked_dir(tmp_path):
    import os

    import pytest

    out, outside = tmp_path / "o", tmp_path / "outside"
    (outside / "empty").mkdir(parents=True)
    (out / "kb").mkdir(parents=True)
    try:
        os.symlink(outside, out / "kb" / "link", target_is_directory=True)
    except OSError:
        try:  # Windows without symlink rights: a directory junction is the same risk
            import _winapi
            _winapi.CreateJunction(str(outside), str(out / "kb" / "link"))
        except (ImportError, OSError):
            pytest.skip("cannot create symlinks or junctions here")
    _manifest(out, "kb/link/x.md")
    _clean_previous(out)
    assert (outside / "empty").is_dir()
