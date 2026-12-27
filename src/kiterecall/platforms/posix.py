"""macOSとLinuxが共有する実装。"""

import os
import shlex
import shutil
import signal
import subprocess
from contextlib import suppress
from pathlib import Path

from . import communicate_or_kill, find_program


def copy_sqlite_file(source: Path, target: Path) -> None:
    shutil.copyfile(source, target)


def program_suffixes(name: str) -> tuple[str, ...]:
    return ("",)


def split_command(line: str) -> list[str]:
    return shlex.split(line)


def command_line(command: list[str]) -> list[str]:
    return command


def _descendants(root: int) -> list[int]:
    """いま親子関係でたどれる子孫。``ps`` が使えなければ空。"""
    ps = find_program("ps")
    if not ps:
        return []
    children: dict[int, list[int]] = {}
    try:
        table = subprocess.run([ps, "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=2, check=True)
        for line in table.stdout.splitlines():
            pid, parent = (int(value) for value in line.split())
            children.setdefault(parent, []).append(pid)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    found = [root]
    for pid in found:  # 見つけた子を後ろに足しながら、孫をたどる
        found.extend(children.get(pid, []))
    return found[1:]


def run_bounded(command: list[str], text: str, timeout: float, env: dict[str, str] | None = None) -> str:
    # 呼び出し元と同じセッションとグループで起動する。端末で合言葉を聞けて、呼び出し元ごと止められる。
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env
    )

    def kill_tree() -> None:
        try:
            # 終わったプロセスの番号は再利用されうるので、たどらない。
            if process.poll() is None:
                # 親を止めると親子関係をたどれなくなるので、先に一覧を作る。
                for pid in _descendants(process.pid):
                    with suppress(OSError):
                        os.kill(pid, signal.SIGKILL)
        finally:
            process.kill()  # 一覧を作る間にもう一度中断されても、直接の子は止める

    return communicate_or_kill(process, text, timeout, kill_tree)


def prepare_process() -> None:
    pass
