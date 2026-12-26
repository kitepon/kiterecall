"""Codex: ユーザーのスキルは $CODEX_HOME/skills（既定は ~/.codex/skills）から読む。"""

import os
from pathlib import Path

from ..platforms import find_program

NAME = "codex"
NOTES = """## Running in Codex

- `open` and `keep` call the TypeSafe API and use Chrome and a history
  connection (socket or named pipe) outside the work tree. They
  fail in the default sandbox, so ask to run them outside it (escalated permissions).
- They can take a minute, including starting the dedicated Chrome. Set the command timeout to 3 minutes (180000 ms).
"""


def _home() -> Path:
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))


def detect() -> bool:
    return find_program("codex") is not None or _home().is_dir()


def skill_dir() -> Path:
    return _home() / "skills" / "kiterecall"
