"""普段使うChromeのKiteTab中継か拡張機能のホスト。公開の入口（``kitetab relay``、接続先ファイル、CDPの口）だけを使う。

KiteTab 1.0では拡張機能のホストが接続先を書くので、ここからは何も起動せず、そのファイルも消さない。
中継はほかの利用者と共有するので、止めるのは版の古い中継と、以前の専用の中継だけ。
"""

import hmac
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import time
from contextlib import suppress
from pathlib import Path

import websockets
from filelock import FileLock
from websockets.sync.client import connect

from . import platforms
from .paths import chrome_user_data_dir, data_dir, env_path
from .platforms import BrowserSetupError

DEFAULT_PORT = 9223  # kitetab の既定
START_SECONDS = 10
VERSION_SECONDS = 5
_PROOF_KEY = re.compile(r"(?:[0-9a-f]{2}){16,}")
_VERSION = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)(?:-[0-9A-Za-z.-]+)?")
_MIN_KITETAB = (0, 1, 3)  # これより前の中継は、Chromeのポートの持ち主を確かめない
_TOO_OLD = "kitetab 0.1.3 or newer is required. Run: npm install -g kitetab@latest"
_EXTENSION_KITETAB = (1, 0, 0)  # これ以降は中継でなく、拡張機能でChromeとつなぐ


def _no_host(path: Path) -> BrowserSetupError:
    return BrowserSetupError(
        "KiteTab does not answer. Open Google Chrome with the KiteTab extension (first time: run npx kitetab@latest setup,"
        f" then agree in the KiteTab popup) and run again. Endpoint file: {path}"
    )


def state_file() -> Path:
    return env_path("KITETAB_STATE_FILE") or Path.home() / ".config" / "kitetab" / "endpoint"


def _endpoint(path: Path) -> dict | None:
    """接続先ファイルの内容。``url`` と ``token`` が読めなければ None。``proofKey`` は確かめない。"""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        return state if all(isinstance(state[key], str) and state[key] for key in ("url", "token")) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _usable(state: dict) -> bool:
    """本人確認ができ、版が足りている中継の接続先か。"""
    key, version = state.get("proofKey"), state.get("version")
    found = _VERSION.fullmatch(version) if isinstance(version, str) else None
    return bool(
        isinstance(key, str) and _PROOF_KEY.fullmatch(key) and found
        and tuple(map(int, found.groups())) >= _MIN_KITETAB
    )


def read_state() -> dict | None:
    """使える中継の接続先。"""
    state = _endpoint(state_file())
    return state if state and _usable(state) else None


def _connect(state: dict, path: str, headers: dict, open_timeout: float, close_timeout: float):
    return connect(
        f"{state['url']}/{path}",
        additional_headers={"Authorization": f"Bearer {state['token']}", **headers},
        proxy=None,
        open_timeout=open_timeout,
        close_timeout=close_timeout,
        max_size=None,
    )


def open_socket(state: dict, path: str, open_timeout: float = 10, close_timeout: float = 2):
    """接続し、相手が接続先ファイルの ``proofKey`` を持つ中継であることを確かめる。"""
    nonce = secrets.token_hex(16)
    connection = _connect(state, path, {"X-KiteTab-Nonce": nonce}, open_timeout, close_timeout)
    expected = hmac.new(bytes.fromhex(state["proofKey"]), nonce.encode("ascii"), "sha256").hexdigest()
    given = connection.response.headers.get_all("X-KiteTab-Proof")
    if len(given) == 1 and hmac.compare_digest(given[0].encode("utf-8", "replace"), expected.encode("ascii")):
        return connection
    # 偽の相手の終了の挨拶は待たず、すぐに切る。
    with suppress(OSError):
        connection.socket.shutdown(socket.SHUT_RDWR)
    connection.socket.close()
    raise websockets.InvalidHandshake("Invalid KiteTab relay proof")


def _finished(connection) -> bool:
    """中継はChromeに触れずにすぐ閉じる。"""
    try:
        with connection:
            connection.recv(timeout=2)
    except websockets.ConnectionClosedOK:
        return True
    return True


def _control(state: dict | None, verb: str) -> bool:
    """タブにもChromeにも触らない入口。応答したのが本人確認のできる中継ならTrue。"""
    if state is None:
        return False
    try:
        return _finished(open_socket(state, f"_probe/{verb}", open_timeout=2, close_timeout=0.2))
    except (OSError, TimeoutError, ValueError, websockets.WebSocketException):
        return False


def _shutdown_unverified(state: dict) -> None:
    """本人確認のできない古い中継へ終了を頼む。できなくてもよい。"""
    with suppress(OSError, TimeoutError, ValueError, websockets.WebSocketException):
        _finished(_connect(state, "_probe/shutdown", {}, open_timeout=2, close_timeout=0.2))


def running() -> bool:
    return _control(read_state(), "close")


def kitetab() -> str:
    executable = platforms.find_program("kitetab")
    if not executable:
        raise BrowserSetupError("kitetab was not found. With Node.js 22+, run: npm install -g kitetab@latest")
    return executable


def _installed_version(executable: str) -> tuple[int, ...]:
    """入っている ``kitetab`` の版。使えない版なら、中継を止めたりファイルを消したりする前に知らせる。"""
    os_layer = platforms.current()
    line = os_layer.command_line([executable, "--version"])
    try:
        out = os_layer.run_bounded(line, "", VERSION_SECONDS, env=platforms.without_typesafe(os.environ))
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 64:  # --version を知らない古いCLI
            raise BrowserSetupError(_TOO_OLD) from exc
        raise BrowserSetupError(f"Cannot start the KiteTab relay: {exc}") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BrowserSetupError(f"Cannot start the KiteTab relay: {exc}") from exc
    found = _VERSION.fullmatch(out.strip())
    if not found:
        raise BrowserSetupError(f"Cannot start the KiteTab relay: kitetab --version printed {out.strip()!r}")
    version = tuple(map(int, found.groups()))
    if version < _MIN_KITETAB:
        raise BrowserSetupError(_TOO_OLD)
    return version


def _port_free(port: int) -> bool:
    with socket.socket() as probe:
        if os.name != "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def ensure() -> None:
    """中継が応答しなければ、呼び出し元から切り離して起動する。Chromeは起動しない。"""
    if running():
        return
    path = state_file()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with FileLock(path.with_name(f"{path.name}.lock"), timeout=30, mode=0o600):
        if running():
            return
        old = _endpoint(path)
        if old and old.get("mode") == "extension":
            raise _no_host(path)
        executable = kitetab()
        if _installed_version(executable) >= _EXTENSION_KITETAB:
            raise _no_host(path)
        command = [executable, "relay", "--user-data-dir", str(chrome_user_data_dir()), "--state-file", str(path)]
        if old and not _usable(old):
            _shutdown_unverified(old)
        # 古い接続先を消し、下の待ちが新しい中継の書いた内容だけを見るようにする。
        path.unlink(missing_ok=True)
        port = DEFAULT_PORT if _port_free(DEFAULT_PORT) else 0  # 利用者は接続のたびに接続先ファイルを読む
        try:
            platforms.current().launch_detached([*command, "--port", str(port)])
        except (OSError, RuntimeError) as exc:
            raise BrowserSetupError(f"Cannot start the KiteTab relay: {exc}") from exc
        deadline = time.monotonic() + START_SECONDS
        while not running():
            new = _endpoint(path)
            if new and not _usable(new):
                _shutdown_unverified(new)
                path.unlink(missing_ok=True)
                raise BrowserSetupError(_TOO_OLD)
            if time.monotonic() > deadline:
                by_hand = " ".join(command)
                raise BrowserSetupError(f"The KiteTab relay does not answer. Run this by hand to see why: {by_hand}")
            time.sleep(0.2)


def remove_legacy_relay() -> None:
    """専用Chrome向けの版が置いた専用の中継を止めて消す。shortcut: 二つ先の版で削除する。"""
    folder = data_dir() / "relay"
    if not folder.is_dir():
        return
    if state := _endpoint(folder / "endpoint"):
        _shutdown_unverified(state)
    shutil.rmtree(folder, ignore_errors=True)
