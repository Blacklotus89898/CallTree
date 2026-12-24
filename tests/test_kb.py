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
