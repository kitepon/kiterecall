"""macOS。"""

import os
import subprocess
from pathlib import Path

from . import without_typesafe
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


def data_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "KiteRecall"


def legacy_data_dir() -> Path:
    return data_dir().with_name("JevBookmarks")


def default_chrome_dirs() -> list[Path]:
    return [Path.home() / "Library" / "Application Support" / "Google" / "Chrome"]


def launch_detached(command: list[str]) -> None:
    subprocess.Popen(
        command,
        env=without_typesafe(os.environ),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
