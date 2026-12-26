"""Cursor（エディターとcursor-agent）: ユーザーのスキルは ~/.cursor/skills から読む。"""

from pathlib import Path

from ..platforms import find_program

NAME = "cursor"
NOTES = """## Running in Cursor

- `open` and `keep` use the network and Chrome. In a sandboxed terminal, ask to run them outside the sandbox.
- They can take a minute, including starting the dedicated Chrome. Do not cut them off; wait until they finish.
"""


def detect() -> bool:
    return find_program("cursor-agent") is not None or (Path.home() / ".cursor").is_dir()


def skill_dir() -> Path:
    return Path.home() / ".cursor" / "skills" / "kiterecall"
