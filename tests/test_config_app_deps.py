"""`config` for apps that import packages uvx's environment won't have (#292).

The printed command launched `uvx streamlit-mcp`, whose isolated environment lacks the app's own
packages, so the server loaded such an app with zero widgets while `check --mcp` passed locally.
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

from streamlit_mcp.cli import _uvx_missing, main


def _config(capsys, *argv):
    rc = main(["config", *argv])
    c = capsys.readouterr()
    return rc, c.out, c.err


def _app(tmp_path, src, name="app.py"):
    p = tmp_path / name
    p.write_text(src, encoding="utf-8")
    return p


# pytest is installed in the test environment but is not a streamlit-mcp dependency.
NEEDS_PYTEST = "import streamlit as st\nimport pytest\nst.selectbox('S', ['a'])\n"


def test_with_adds_packages_to_uvx(tmp_path, capsys):
    app = _app(tmp_path, NEEDS_PYTEST)
    rc, out, err = _config(capsys, str(app), "--with", "pytest", "--with", "plotly")
    assert rc == 0 and err == ""  # every missing package is covered, so no note
    entry = json.loads(out)["mcpServers"]["streamlit-mcp"]
    assert entry == {"command": "uvx", "args": ["--with", "pytest", "--with", "plotly",
                                                "streamlit-mcp", "serve", str(app.resolve())]}
    rc, out, _ = _config(capsys, str(app), "--with", "pytest", "--client", "claude-code")
    assert shlex.split(out)[4:8] == ["--", "uvx", "--with", "pytest"]


def test_local_launches_this_environments_executable(tmp_path, capsys):
    app = _app(tmp_path, NEEDS_PYTEST)
    rc, out, err = _config(capsys, str(app), "--local")
    assert rc == 0 and err == ""  # --local sees the packages installed here: no note
    entry = json.loads(out)["mcpServers"]["streamlit-mcp"]
    exe = Path(entry["command"])
    assert exe.is_file() and exe.stem == "streamlit-mcp"
    assert exe.parent == Path(sys.executable).parent
    assert entry["args"] == ["serve", str(app.resolve())]


def test_local_also_shapes_the_http_start_command(tmp_path, capsys):
    app = _app(tmp_path, "import streamlit as st\n")
    rc, out, err = _config(capsys, str(app), "--local", "--transport", "http")
    assert rc == 0 and json.loads(out)["mcpServers"]["streamlit-mcp"]["url"].endswith("/mcp")
    start = shlex.split(err.split("# start the server with: ", 1)[1].strip(), posix=False)
    assert Path(start[0].strip("'\"")).stem == "streamlit-mcp" and start[1] == "serve"


def test_local_and_with_together_are_refused(tmp_path, capsys):
    rc, out, err = _config(capsys, str(_app(tmp_path, "")), "--local", "--with", "x")
    assert rc == 1 and out == "" and "--local" in err


def test_default_notes_a_package_uvx_lacks(tmp_path, capsys):
    app = _app(tmp_path, NEEDS_PYTEST)
    rc, out, err = _config(capsys, str(app))
    assert rc == 0
    assert json.loads(out)["mcpServers"]["streamlit-mcp"]["command"] == "uvx"  # default unchanged
    assert "pytest" in err and "--with pytest" in err and "--local" in err


def test_no_note_for_stdlib_streamlit_deps_and_sibling_modules(tmp_path, capsys):
    _app(tmp_path, "", name="helper.py")
    (tmp_path / "pkg").mkdir()
    app = _app(tmp_path, "import os, json\nfrom datetime import date\nimport streamlit as st\n"
                         "import pandas as pd\nimport numpy\nimport helper\nfrom pkg import x\n"
                         "from . import rel\nimport streamlit_mcp\n")
    rc, out, err = _config(capsys, str(app))
    assert rc == 0 and err == ""


def test_uvx_missing_names_an_uninstalled_module_as_is():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        app = Path(d) / "a.py"
        app.write_text("import not_a_real_pkg_287\nimport pytest\n", encoding="utf-8")
        assert _uvx_missing(app) == [("not_a_real_pkg_287", True), ("pytest", False)]
        app.write_text("this is not python (", encoding="utf-8")
        assert _uvx_missing(app) == []  # best-effort: an unparsable app gets no note


def test_an_uninstalled_package_gets_its_pypi_name(monkeypatch, tmp_path, capsys):
    # As under `uvx streamlit-mcp config`: sklearn and cv2 aren't installed where config runs.
    import importlib.metadata as md
    real = md.packages_distributions()
    monkeypatch.setattr(md, "packages_distributions",
                        lambda: {k: v for k, v in real.items() if k not in ("sklearn", "cv2")})
    app = _app(tmp_path, "import streamlit as st, sklearn, cv2\nimport mysterypkg_292\n")
    assert _uvx_missing(app) == [("mysterypkg_292", True), ("opencv-python", False),
                                 ("scikit-learn", False)]
    rc, out, err = _config(capsys, str(app))
    assert rc == 0
    assert "--with opencv-python" in err and "--with scikit-learn" in err
    assert "--with sklearn" not in err and "--with cv2" not in err
    assert "mysterypkg_292 is not installed here" in err and "named differently" in err


def test_no_guess_caveat_when_every_name_is_known(tmp_path, capsys):
    rc, out, err = _config(capsys, str(_app(tmp_path, NEEDS_PYTEST)))
    assert "--with pytest" in err and "named differently" not in err
