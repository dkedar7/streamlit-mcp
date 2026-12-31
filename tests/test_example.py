"""`streamlit-mcp example` writes the app the README's first commands use (#162)."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from streamlit_mcp.cli import main

ROOT = Path(__file__).parent.parent


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize("page", ["README.md", "docs/index.md"])
def test_the_first_commands_in_the_docs_run_in_an_empty_folder(folder, capsys, page):
    block = (ROOT / page).read_text(encoding="utf-8").split("streamlit-mcp example\n")[1]
    commands = re.findall(r"^streamlit-mcp ((?:inspect|call|check) .*)$",
                          block.split("```")[0], re.M)
    assert commands[0].startswith("inspect") and commands[1].startswith("call")
    assert main(["example"]) == 0
    for command in commands:
        assert main(shlex.split(command)) == 0, command
    assert "[success] Saved Ada on the Free plan" in capsys.readouterr().out


def test_every_command_it_prints_works(folder, capsys):
    assert main(["example"]) == 0
    commands = re.findall(r"^  streamlit-mcp (.*)$", capsys.readouterr().out, re.M)
    assert [c.split()[0] for c in commands] == ["inspect", "call", "check", "config"]
    for command in commands:
        assert main(shlex.split(command)) == 0, command
    out = capsys.readouterr().out
    assert "Saved Ada on the Pro plan" in out and "[metric] Monthly cost: $12" in out
    assert "Not checked:\n  Save" in out and "FAIL" not in out


def test_it_keeps_an_existing_file(folder, capsys):
    (folder / "app.py").write_text("mine", encoding="utf-8")
    assert main(["example"]) == 1
    assert "already exists" in capsys.readouterr().err
    assert (folder / "app.py").read_text(encoding="utf-8") == "mine"
    assert main(["example", "my app.py"]) == 0
    assert 'inspect "my app.py"' in capsys.readouterr().out


def test_a_folder_that_is_not_there_is_a_clean_error(folder, capsys):
    assert main(["example", "nope/app.py"]) == 1
    assert "couldn't write" in capsys.readouterr().err
