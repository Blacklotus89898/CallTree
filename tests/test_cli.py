from pathlib import Path

from calltree.cli import main

FIX = Path(__file__).parent / "fixtures"


def test_cli_py_app(tmp_path, capsys):
    assert main([str(FIX / "py_app"), "--out", str(tmp_path / "o")]) == 0
    assert (tmp_path / "o" / "CALLTREE.md").is_file()
    out = capsys.readouterr().out
    assert "files parsed: 3" in out and "entry points: 1" in out and "resolved:" in out


def test_cli_broken_counts_errors(tmp_path, capsys):
    assert main([str(FIX / "broken"), "--out", str(tmp_path)]) == 0
    assert "files with errors: 1" in capsys.readouterr().out


def test_cli_noentry_warns(tmp_path, capsys):
    assert main([str(FIX / "noentry"), "--out", str(tmp_path)]) == 0
    assert "no entry point" in capsys.readouterr().err


def test_cli_bad_repo(tmp_path, capsys):
    assert main([str(tmp_path / "missing")]) == 2
    assert "not a directory" in capsys.readouterr().err


def test_cli_explicit_entry_and_json(tmp_path):
    assert main([str(FIX / "py_app"), "--entry", "svc/core.py:helper", "--json", "--show-external",
                 "--out", str(tmp_path)]) == 0
    assert (tmp_path / "graph.json").is_file()
    assert "ext: os" in (tmp_path / "svc_core_py_helper.mmd").read_text(encoding="utf-8")
