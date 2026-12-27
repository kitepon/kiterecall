"""macOSとLinuxが共有する実装。マニフェストは専用プロファイルに置き、履歴接続はUnixソケットを使う。"""

import hashlib
import os
import shlex
import signal
import socket
import socketserver
import stat
import subprocess
import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from . import BrowserSetupError, communicate_or_kill, find_program


def socket_path(data_dir: Path) -> Path:
    identity = hashlib.sha256(str(data_dir.resolve()).encode()).hexdigest()[:12]
    return Path("/tmp") / f"kiterecall-{os.getuid()}-{identity}" / "bridge.sock"


def manifest_dir(data_dir: Path) -> Path:
    return data_dir / "chrome-profile" / "NativeMessagingHosts"


def host_executable(root: Path) -> Path:
    host = root / "bin" / "native-host"
    if not os.access(host, os.X_OK) or not (root / ".venv" / "bin" / "python").is_file():
        raise BrowserSetupError(
            f"{root} has no .venv or no bin/native-host. Run `uv sync --locked` in the KiteRecall checkout "
            "and install it with `uv tool install --editable .`"
        )
    return host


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


def run_bounded(command: list[str], text: str, timeout: float) -> str:
    # 呼び出し元と同じセッションとグループで起動する。端末で合言葉を聞けて、呼び出し元ごと止められる。
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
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


def register_host(manifest: Path) -> None:
    pass


def prepare_process() -> None:
    pass


def remove_ipc_dir(data_dir: Path) -> None:
    """履歴接続のソケット用フォルダーを、空なら消す。使用中なら残る。"""
    try:
        socket_path(data_dir).parent.rmdir()
    except OSError:
        pass


def unregister_host(name: str, only_inside: list[Path] | None = None) -> None:
    pass


def _prepare_socket(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.parent.stat().st_uid != os.getuid() or stat.S_IMODE(path.parent.stat().st_mode) != 0o700:
        raise RuntimeError("The history connection directory has a wrong owner or mode")
    os.chmod(path.parent, 0o700)
    if path.exists():
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.connect(str(path))
        except OSError:
            path.unlink()
        else:
            raise RuntimeError("The Chrome history host is already running")
        finally:
            probe.close()
    return str(path)


def serve(data_dir: Path, answer: Callable[[bytes], bytes], pump: Callable[[], None]) -> None:
    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    class Handler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            self.wfile.write(answer(self.rfile.readline(64_000)) + b"\n")

    address = _prepare_socket(socket_path(data_dir))
    with Server(address, Handler) as server:
        os.chmod(address, 0o600)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            pump()
        finally:
            server.shutdown()
            worker.join()
            os.unlink(address)
            remove_ipc_dir(data_dir)


def ask(data_dir: Path, request: bytes) -> str:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(45)
        connection.connect(str(socket_path(data_dir)))
        connection.sendall(request + b"\n")
        with connection.makefile("r", encoding="utf-8") as stream:
            return stream.readline(4_000_000)
