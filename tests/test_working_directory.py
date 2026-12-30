"""The directory an app runs in (#243, #245): its own for an absolute path (what an MCP client
config uses), the current one for a relative path (as `streamlit run` does), or --cwd."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from streamlit_mcp.cli import main

APP = '''import streamlit as st
st.write("read: " + open("data.txt").read())
'''


@pytest.fixture
def project(tmp_path, monkeypatch):
    """repo/src/app.py, with a data.txt in both folders, and a shell somewhere else."""
    src = tmp_path / "repo" / "src"
    src.mkdir(parents=True)
    (src / "app.py").write_text(APP)
    (src / "data.txt").write_text("app folder")
    (tmp_path / "repo" / "data.txt").write_text("repo root")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    return tmp_path / "repo"


def test_an_absolute_path_runs_in_the_apps_folder(project, capsys):
    before = os.getcwd()
    assert main(["call", str(project / "src" / "app.py"), "--read", "--strict"]) == 0
    assert "read: app folder" in capsys.readouterr().out
    assert os.getcwd() == before


def test_a_relative_path_keeps_the_current_folder(project, capsys, monkeypatch):
    monkeypatch.chdir(project)
    assert main(["call", "src/app.py", "--read", "--strict"]) == 0
    assert "read: repo root" in capsys.readouterr().out


@pytest.mark.parametrize("command", [["call", "--read"], ["call", "--mcp", "--read"],
                                     ["inspect", "--layout"]])
def test_cwd_overrides(project, capsys, command):
    argv = [command[0], str(project / "src" / "app.py"), *command[1:], "--cwd", str(project)]
    assert main([*argv, "--strict"]) == 0
    assert "read: repo root" in capsys.readouterr().out


def test_cwd_must_be_a_directory(project, capsys):
    assert main(["check", str(project / "src" / "app.py"), "--cwd", "nope"]) == 1
    assert "is not a directory" in capsys.readouterr().err


def test_a_relative_app_path_is_resolved_before_moving(project, capsys, monkeypatch):
    monkeypatch.chdir(project)
    assert main(["call", "src/app.py", "--cwd", "src", "--read", "--strict"]) == 0
    assert "read: app folder" in capsys.readouterr().out


def _args(capsys, *argv):
    assert main(["config", *argv]) == 0
    out = capsys.readouterr()
    return json.loads(out.out)["mcpServers"]["streamlit-mcp"]["args"], out.err


def test_config_keeps_the_folder_a_relative_path_runs_in(project, capsys, monkeypatch):
    monkeypatch.chdir(project)
    args, err = _args(capsys, "src/app.py")
    assert args[args.index("--cwd") + 1] == str(project.resolve())
    assert "the app will run in" in err


def test_config_adds_no_cwd_when_the_default_is_the_same(project, capsys, monkeypatch):
    assert "--cwd" not in _args(capsys, str(project / "src" / "app.py"))[0]
    monkeypatch.chdir(project / "src")
    assert "--cwd" not in _args(capsys, "app.py")[0]


def test_config_makes_an_explicit_cwd_absolute(project, capsys, monkeypatch):
    monkeypatch.chdir(project)
    args, _ = _args(capsys, "src/app.py", "--cwd", "src")
    assert args[args.index("--cwd") + 1] == str((project / "src").resolve())


def test_secrets_are_found_from_another_folder(tmp_path):
    """#245: with an [auth] section, st.user.is_logged_in is False in a browser; the app crashed
    when the server started anywhere but the app's folder. Needs a new process, because Streamlit
    settles where secrets.toml is when it's imported."""
    app = tmp_path / "proj" / "app.py"
    (app.parent / ".streamlit").mkdir(parents=True)
    (app.parent / ".streamlit" / "secrets.toml").write_text(
        '[auth]\nredirect_uri = "http://localhost/cb"\ncookie_secret = "x"\nclient_id = "c"\n'
        'client_secret = "s"\nserver_metadata_url = "http://localhost/meta"\n')
    app.write_text("import streamlit as st\n"
                   "st.write('welcome' if st.user.is_logged_in else 'please log in')\n")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    r = subprocess.run([sys.executable, "-m", "streamlit_mcp.cli", "call", str(app), "--read",
                        "--strict"], cwd=tmp_path, env=env, capture_output=True, text=True,
                       timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "please log in" in r.stdout


def test_bearer_token_file_is_relative_to_the_shell(project, monkeypatch):
    import streamlit_mcp.server as server
    Path("token.txt").write_text("s3cret")
    seen = {}
    monkeypatch.setattr(server, "serve", lambda app, **kw: seen.update(kw, cwd=os.getcwd()))
    assert main(["serve", str(project / "src" / "app.py"), "--transport", "http",
                 "--bearer-token-file", "token.txt"]) == 0
    assert seen["guard"].bearer_token == "s3cret"
    assert Path(seen["cwd"]).resolve() == (project / "src").resolve()
