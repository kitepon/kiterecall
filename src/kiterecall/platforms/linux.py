"""Linux: Google ChromeはXDG設定のNativeMessagingHostsフォルダーからマニフェストを読む。"""

import os
import subprocess
from pathlib import Path

from . import find_program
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
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "kiterecall"


def legacy_data_dir() -> Path:
    return data_dir().with_name("jev-bookmarks")


def chrome_executable() -> Path:
    for command in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if executable := find_program(command):
            return Path(executable)
    raise RuntimeError("Chrome or Chromium was not found. Install it with your OS package manager")


def _session_environment() -> dict[str, str]:
    environment = dict(os.environ)
    environment.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return environment


def _user_manager_environment(systemctl: str, environment: dict[str, str]) -> set[str] | None:
    """ユーザーのsystemdが持つ環境変数の名前。使えなければNone。"""
    try:
        completed = subprocess.run(
            [systemctl, "--user", "show-environment"],
            env=environment,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    return {line.split("=", 1)[0] for line in completed.stdout.splitlines()}


def launch_detached(command: list[str], window: bool) -> None:
    environment = _session_environment()
    displays = {"WAYLAND_DISPLAY", "DISPLAY"}
    # ログイン中の画面セッションはユーザーのsystemdが持っている。そこから起動すれば、SSHやハーネスの
    # 実行環境に画面の変数が無くても開け、ハーネスのコマンドが終わっても巻き込まれない。
    systemd_run, systemctl = find_program("systemd-run"), find_program("systemctl")
    manager = _user_manager_environment(systemctl, environment) if systemd_run and systemctl else None
    if manager is not None and (not window or manager & displays):
        # systemdの環境には、nvmなどで入れた node への道が無いことがある。
        # データの場所の指定も渡す。渡さないと、Chromeが起動するNative Messaging hostが別の場所を待ち受ける。
        passed = [f"--setenv={name}={environment[name]}"
                  for name in ("PATH", "KITERECALL_HOME", "XDG_DATA_HOME") if name in environment]
        command = [systemd_run, "--user", "--collect", "--quiet", *passed, "--", *command]
    elif window and not any(os.environ.get(name) for name in displays):
        raise RuntimeError("No desktop session found. Run this while logged in to the desktop")
    subprocess.Popen(
        command,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
