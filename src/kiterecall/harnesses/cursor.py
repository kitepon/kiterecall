"""Cursor（エディターとcursor-agent）: ユーザーのスキルは ~/.cursor/skills から読む。"""

from pathlib import Path

from ..platforms import find_program

NAME = "cursor"
NOTES = """## Cursorでの実行

- `open` と `keep` はネットワークとChromeを使う。サンドボックス内のターミナルでは、外での実行を求める。
- 専用Chromeの起動を含めて1分かかることがある。途中で打ち切らず、終了まで待つ。
"""


def detect() -> bool:
    return find_program("cursor-agent") is not None or (Path.home() / ".cursor").is_dir()


def skill_dir() -> Path:
    return Path.home() / ".cursor" / "skills" / "kiterecall"
