"""KiteTab中継。公開の入口（``kitetab relay``、接続先ファイル、CDPの口）だけを使う。"""

import json
import os
import shutil
import socket
import time
from urllib.parse import urlsplit

import websockets
from filelock import FileLock
from websockets.sync.client import connect

from . import platforms
from .install import BrowserSetupError
from .paths import data_dir

DEFAULT_PORT = 9224  # 普段使うChrome向けのKiteTab（9223）と分ける
START_SECONDS = 10


def state_file():
    return data_dir() / "relay" / "endpoint"


def read_state() -> dict | None:
    try:
        state = json.loads(state_file().read_text(encoding="utf-8"))
        return state if state["url"] and state["token"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def open_socket(state: dict, path: str, open_timeout: float = 10, close_timeout: float = 2):
    return connect(
        f"{state['url']}/{path}",
        additional_headers={"Authorization": f"Bearer {state['token']}"},
        proxy=None,
        open_timeout=open_timeout,
        close_timeout=close_timeout,
        max_size=None,
    )


def _control(state: dict | None, verb: str) -> bool:
    """タブにもChromeにも触らない入口。応答したのがこの端末の中継ならTrue。"""
    if state is None:
        return False
    try:
        # 中継はChromeに触れずにすぐ答える。答えない相手を長く待たない。
        with open_socket(state, f"_probe/{verb}", open_timeout=2, close_timeout=0.2) as connection:
            connection.recv(timeout=2)
    except websockets.ConnectionClosedOK:
        return True
    except (OSError, TimeoutError, websockets.WebSocketException):
        return False
    return True


def running() -> bool:
    return _control(read_state(), "close")


def kitetab() -> str:
    executable = platforms.find_program("kitetab")
    if not executable:
        raise BrowserSetupError("kitetab was not found. With Node.js 22+, run: npm install -g kitetab")
    return executable


def _port_free(port: int) -> bool:
    with socket.socket() as probe:
        if os.name != "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _last_port(state: dict | None) -> int:
    try:
        return urlsplit(state["url"]).port or DEFAULT_PORT
    except (AttributeError, TypeError, ValueError):
        return DEFAULT_PORT


def ensure(profile) -> None:
    """中継が応答しなければ、呼び出し元から切り離して起動する。Chromeは起動しない。"""
    if running():
        return
    directory = state_file().parent
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with FileLock(directory / "start.lock", timeout=30, mode=0o600):
        if running():
            return
        executable = kitetab()
        port = _last_port(read_state())
        # 古い接続先を消し、下の待ちが新しい中継の書いた内容だけを見るようにする。
        state_file().unlink(missing_ok=True)
        if not _port_free(port):
            port = 0  # 動いているMCPサーバーは、接続のたびに接続先ファイルを読むので追従する
        command = [executable, "relay", "--user-data-dir", str(profile), "--state-file", str(state_file())]
        try:
            platforms.current().launch_detached([*command, "--port", str(port)], window=False)
        except (OSError, RuntimeError) as exc:
            raise BrowserSetupError(f"Cannot start the KiteTab relay: {exc}") from exc
        deadline = time.monotonic() + START_SECONDS
        while not running():
            if time.monotonic() > deadline:
                by_hand = " ".join(command)
                raise BrowserSetupError(f"The KiteTab relay does not answer. Run this by hand to see why: {by_hand}")
            time.sleep(0.2)


def stop() -> bool:
    stopped = _control(read_state(), "shutdown")
    shutil.rmtree(state_file().parent, ignore_errors=True)
    return stopped
