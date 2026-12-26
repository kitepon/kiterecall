"""Claude Code: ユーザーのスキルは ~/.claude/skills から読む。"""

import shutil
from pathlib import Path

NAME = "claude"
NOTES = """## Claude Codeでの実行

- `open` と `keep` は専用Chromeの起動を含めて1分かかることがある。Bashツールの `timeout` を180000にして待つ。
"""


def detect() -> bool:
    return shutil.which("claude") is not None or (Path.home() / ".claude").is_dir()


def skill_dir() -> Path:
    return Path.home() / ".claude" / "skills" / "kiterecall"
