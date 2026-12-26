import json
import re
import sys
from pathlib import Path

import pytest

from kiterecall import __version__, cli

ROOT = Path(__file__).resolve().parents[1]


def test_version_is_the_same_everywhere(monkeypatch, capsys):
    assert f'version = "{__version__}"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))["version"] == __version__
    assert re.search(r"^## (\S+)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)[1] == __version__
    monkeypatch.setattr(cli.platforms.current(), "prepare_process", lambda: None)
    monkeypatch.setattr(sys, "argv", ["kiterecall", "--version"])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 0 and capsys.readouterr().out == f"kiterecall {__version__}\n"


def test_mcp_takes_no_arguments(monkeypatch, capsys):
    monkeypatch.setattr(cli.platforms.current(), "prepare_process", lambda: None)
    monkeypatch.setattr(cli, "_operate", lambda command, args: pytest.fail("起動した"))
    monkeypatch.setattr(sys, "argv", ["kiterecall", "mcp", "--scope", "x&y"])
    with pytest.raises(SystemExit):
        cli.main()
    assert json.loads(capsys.readouterr().out)["code"] == "UsageError"
