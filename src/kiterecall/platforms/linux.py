"""Linux: XDG の場所を使い、ログイン中のユーザーの systemd から中継を起動する。"""

import os
import subprocess
from pathlib import Path

from . import find_program, without_typesafe
from .posix import command_line, copy_sqlite_file, prepare_process, program_suffixes, run_bounded, split_command

__all__ = [
    "command_line",
    "copy_sqlite_file",
    "data_dir",
    "default_chrome_dirs",
    "launch_detached",
    "legacy_data_dir",
    "prepare_process",
    "program_suffixes",
    "run_bounded",
    "split_command",
]
# systemd の環境には、nvmなどで入れた node への道や、場所の指定が無いことがある。
_PASSED = ("PATH", "KITERECALL_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "KITETAB_CHROME_DIR", "KITETAB_STATE_FILE")


def _xdg(name: str, default: Path) -> Path:
    value = os.environ.get(name, "")
    return Path(value) if os.path.isabs(value) else default  # XDGの決まりで、相対パスは無視する


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", Path.home() / ".local" / "share") / "kiterecall"


def legacy_data_dir() -> Path:
    return data_dir().with_name("jev-bookmarks")


def default_chrome_dirs() -> list[Path]:
    config = _xdg("XDG_CONFIG_HOME", Path.home() / ".config")
    return [config / "google-chrome", config / "chromium"]


def _session_environment() -> dict[str, str]:
    environment = without_typesafe(os.environ)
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


def launch_detached(command: list[str]) -> None:
    environment = _session_environment()
    # ユーザーのsystemdから起動すれば、ハーネスのコマンドが終わっても巻き込まれない。
    systemd_run, systemctl = find_program("systemd-run"), find_program("systemctl")
    manager = _user_manager_environment(systemctl, environment) if systemd_run and systemctl else None
    if manager is not None:
        passed = [f"--setenv={name}={environment[name]}" for name in _PASSED if name in environment]
        unset = sorted(name for name in manager if name.upper().startswith("TYPESAFE_"))
        if unset:
            passed.append(f"--property=UnsetEnvironment={' '.join(unset)}")
        command = [systemd_run, "--user", "--collect", "--quiet", *passed, "--", *command]
    subprocess.Popen(
        command,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
