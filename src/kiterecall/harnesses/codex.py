"""Codex: ユーザーのスキルは $CODEX_HOME/skills（既定は ~/.codex/skills）から読む。"""

import os
from pathlib import Path

from ..platforms import find_program

NAME = "codex"
NOTES = """## Codexでの実行

- `open` と `keep` はTypeSafeのAPIへ通信し、作業ツリーの外にある履歴接続（ソケットや名前付きパイプ）とChromeを使う。
  既定のサンドボックスでは失敗するので、サンドボックスの外での実行（昇格した権限）を求めて実行する。
- 専用Chromeの起動を含めて1分かかることがある。コマンドのタイムアウトを3分（180000ミリ秒）にする。
"""


def _home() -> Path:
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))


def detect() -> bool:
    return find_program("codex") is not None or _home().is_dir()


def skill_dir() -> Path:
    return _home() / "skills" / "kiterecall"
