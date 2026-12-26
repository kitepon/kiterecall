"""Claude Code: ユーザーのスキルは ~/.claude/skills から読む。"""

from pathlib import Path

from ..platforms import find_program

NAME = "claude"
NOTES = """## Claude Codeでの実行

- `open` と `keep` は専用Chromeの起動を含めて1分かかることがある。Bashツールの `timeout` を180000にして待つ。
"""


def detect() -> bool:
    return find_program("claude") is not None or (Path.home() / ".claude").is_dir()


def skill_dir() -> Path:
    return Path.home() / ".claude" / "skills" / "kiterecall"
