"""Grok Build: ユーザーのスキルは ~/.grok/skills から読む。"""

from pathlib import Path

from ..platforms import find_program

NAME = "grok"
NOTES = """## Running in Grok Build

- This can take a minute, including starting the dedicated Chrome. 
  Set the command timeout to 3 minutes and wait until it finishes.
"""


def detect() -> bool:
    return find_program("grok") is not None or (Path.home() / ".grok").is_dir()


def skill_dir() -> Path:
    return Path.home() / ".grok" / "skills" / "kiterecall"
