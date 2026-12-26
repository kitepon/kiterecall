"""OSごとの適合層。共通コードはここから今のOSの実装だけを受け取る。

各OSのモジュールは次を持つ。``data_dir`` は呼び出し元が渡し、この層は ``paths`` を読まない。

- ``data_dir()``: 端末共通の設定を置く場所
- ``legacy_data_dir()``: jev-bookmarks が使っていた場所
- ``manifest_dir(data_dir)``: Native Messaging hostのマニフェストを置く場所
- ``host_executable(root)``: Chromeが起動するhostの実行ファイル
- ``register_host(manifest)``: マニフェストをChromeへ知らせる（ファイル配置だけで済むOSは何もしない）
- ``unregister_host(name, only_inside=None)``: その登録を消す。``only_inside`` があれば、その下を指す時だけ
- ``prepare_process()``: CLIの起動直後にOSの都合で必要な準備
- ``chrome_executable()``: OS標準の方法で導入されたChromeの実行ファイル
- ``launch_detached(command, window)``: 呼び出し元が終わっても残るプロセスを起動する。``window`` は画面を持つか
- ``serve(data_dir, answer, pump)``: 同じユーザー専用の接続を開き、``pump()`` が戻るまで ``answer`` で答える
- ``ask(data_dir, request)``: その接続へ要求を一つ送り、応答を返す。失敗は ``ConnectionError`` か ``TimeoutError``
"""

import sys
from types import ModuleType


def current() -> ModuleType:
    if sys.platform == "darwin":
        from . import macos

        return macos
    if sys.platform == "win32":
        from . import windows

        return windows
    if sys.platform.startswith("linux"):
        from . import linux

        return linux
    raise RuntimeError(f"未対応のOSです: {sys.platform}")
