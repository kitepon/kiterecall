"""OSごとの適合層。共通コードはここから今のOSの実装だけを受け取る。

各OSのモジュールは次を持つ。``data_dir`` は呼び出し元が渡し、この層は ``paths`` を読まない。

- ``data_dir()``: 端末共通の設定を置く場所
- ``legacy_data_dir()``: jev-bookmarks が使っていた場所
- ``default_chrome_dirs()``: 普段使うChromeのユーザーデータの場所の候補（先にあるものを使う）
- ``copy_sqlite_file(source, target)``: 使用中かもしれないSQLiteのファイルを写す
- ``prepare_process()``: CLIの起動直後にOSの都合で必要な準備
- ``launch_detached(command)``: 呼び出し元が終わっても残る、画面の無いプロセスを起動する。``TYPESAFE_*`` は渡さない
- ``program_suffixes(name)``: ``find_program`` が名前の後ろに試す拡張子
- ``split_command(line)``: コマンドの1行を引数に分ける
- ``command_line(command)``: ``subprocess`` へ渡して起動する形（``list[str]``。Windowsの ``.cmd`` は ``str``）
- ``run_bounded(command, text, timeout, env=None)``: ``text`` を渡して（``env`` があればその環境で）実行し、
  標準出力を返す。失敗は ``CalledProcessError``、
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


def without_typesafe(environment) -> dict[str, str]:
    """長く動く中継や操作の道具へ渡す環境。TypeSafeのキーやコマンドは渡さない。"""
    return {name: value for name, value in environment.items() if not name.upper().startswith("TYPESAFE_")}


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
