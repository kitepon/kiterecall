"""macOS: ChromeはユーザーのNativeMessagingHostsフォルダーからマニフェストを読む。"""

import os
import subprocess
from pathlib import Path

from .posix import (
    ask,
    command_line,
    host_executable,
    manifest_dir,
    prepare_process,
    program_suffixes,
    register_host,
    remove_ipc_dir,
    run_bounded,
    serve,
    split_command,
    unregister_host,
)

__all__ = [
    "ask",
    "chrome_executable",
    "command_line",
    "data_dir",
    "host_executable",
    "launch_detached",
    "legacy_data_dir",
    "manifest_dir",
    "prepare_process",
    "program_suffixes",
    "register_host",
    "remove_ipc_dir",
    "run_bounded",
    "serve",
    "split_command",
    "unregister_host",
]


def data_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "KiteRecall"


def legacy_data_dir() -> Path:
    return data_dir().with_name("JevBookmarks")


def chrome_executable() -> Path:
    candidates = (
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise RuntimeError("Google Chrome was not found. Install it with the official installer")


def launch_detached(command: list[str], window: bool) -> None:
    if window:
        # 画面を持つのはChromeだけで、アプリとして開く。
        # open はアプリへ環境変数を引き継がないので、データの場所の指定は明示して渡す。
        home = os.environ.get("KITERECALL_HOME")
        passed = ["--env", f"KITERECALL_HOME={home}"] if home else []
        command = ["/usr/bin/open", "-na", str(Path(command[0]).parents[2]), *passed, "--args", *command[1:]]
    subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
