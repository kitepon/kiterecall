"""Claude Code: ユーザーのスキルは ~/.claude/skills から読む。"""

from pathlib import Path

from ..platforms import find_program

NAME = "claude"
NOTES = """## Running in Claude Code

- `open` and `keep` can take a minute, including starting the dedicated Chrome. 
  Set the Bash tool `timeout` to 180000 and wait.
"""


def detect() -> bool:
    return find_program("claude") is not None or (Path.home() / ".claude").is_dir()


def skill_dir() -> Path:
    return Path.home() / ".claude" / "skills" / "kiterecall"
