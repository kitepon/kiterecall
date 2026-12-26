"""Grok Build: ユーザーのスキルは ~/.grok/skills から読む。"""

import shutil
from pathlib import Path

NAME = "grok"
NOTES = """## Grok Buildでの実行

- 専用Chromeの起動を含めて1分かかることがある。コマンドのタイムアウトを3分にして、終了まで待つ。
"""


def detect() -> bool:
    return shutil.which("grok") is not None or (Path.home() / ".grok").is_dir()


def skill_dir() -> Path:
    return Path.home() / ".grok" / "skills" / "kiterecall"
