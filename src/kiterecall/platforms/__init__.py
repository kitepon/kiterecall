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
- ``remove_ipc_dir(data_dir)``: ``serve`` の接続用フォルダーを、空なら消す（フォルダーを残さないOSは何もしない）
- ``ask(data_dir, request)``: その接続へ要求を一つ送り、応答を返す。失敗は ``ConnectionError`` か ``TimeoutError``
- ``program_suffixes(name)``: ``find_program`` が名前の後ろに試す拡張子
- ``split_command(line)``: コマンドの1行を引数に分ける
- ``command_line(command)``: ``subprocess`` へ渡して起動する形（``list[str]``。Windowsの ``.cmd`` は ``str``）
- ``run_bounded(command, text, timeout)``: ``text`` を渡して実行し、標準出力を返す。失敗は ``CalledProcessError``、
  時間切れは ``TimeoutExpired``。時間切れや中断では、コマンドが起動した子孫まで止める。macOSとLinuxでは、
  親が先に終わった子孫と、``ps`` が使えない時の孫は残ることがある。返るまでは
  ``timeout`` + ``ps`` 2秒以内 + 出力の引き取り2秒以内
"""

import os
import subprocess
import sys
from collections.abc import Callable
from contextlib import suppress
from types import ModuleType


class BrowserSetupError(RuntimeError):
    """利用者の設定や導入が要る失敗。"""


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
    raise BrowserSetupError(f"Unsupported operating system: {sys.platform}")


def communicate_or_kill(
    process: subprocess.Popen, text: str, timeout: float, kill_tree: Callable[[], None]
) -> str:
    """``run_bounded`` のOSに共通の部分。抜ける時は先に一家を止め、それから残りの出力を引き取る。"""
    try:
        output, errors = process.communicate(text, timeout=timeout)
    except BaseException:
        kill_tree()
        with suppress(OSError, ValueError, subprocess.TimeoutExpired):
            process.communicate(timeout=2)
        raise
    finally:
        for pipe in (process.stdin, process.stdout, process.stderr):
            with suppress(OSError, ValueError):
                pipe.close()
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, process.args, output, errors)
    return output


def find_program(name: str) -> str | None:
    """``PATH`` の絶対パスの項目だけから探す。実行中のプロジェクトに置かれた同名のファイルは選ばない。"""
    here = os.path.normcase(os.path.realpath(os.getcwd()))
    suffixes = current().program_suffixes(name)
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = entry.strip('"')
        if not os.path.isabs(entry) or os.path.normcase(os.path.realpath(entry)) == here:
            continue
        for suffix in suffixes:
            candidate = os.path.join(entry, name + suffix)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    return None
