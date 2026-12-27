import asyncio
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

import websockets
from filelock import FileLock, Timeout

from . import history_bridge, platforms, relay
from .install import BrowserSetupError, extension_directory, extension_id
from .paths import data_dir


def profile_directory() -> Path:
    return data_dir() / "chrome-profile"


def endpoint(profile: Path) -> str | None:
    """そのプロファイルのChromeが応答するCDPの入口。"""
    try:
        port = (profile / "DevToolsActivePort").read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
        int(port)
    except (IndexError, OSError, ValueError):
        return None
    address = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(f"{address}/json/version", timeout=1) as response:
            payload = json.loads(response.read())
        if not payload.get("webSocketDebuggerUrl"):
            return None
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return address


def _load_extension(address: str) -> None:
    try:
        with urllib.request.urlopen(f"{address}/json/version", timeout=5) as response:
            websocket_url = json.loads(response.read())["webSocketDebuggerUrl"]
    except (KeyError, OSError, TypeError, ValueError, urllib.error.URLError) as exc:
        raise BrowserSetupError(f"Cannot reach the dedicated Chrome to load the extension: {exc}") from exc

    async def load() -> str:
        async with websockets.connect(websocket_url, open_timeout=5, close_timeout=1, proxy=None) as connection:
            request_id = 1
            await connection.send(
                json.dumps(
                    {
                        "id": request_id,
                        "method": "Extensions.loadUnpacked",
                        "params": {"path": str(extension_directory())},
                    }
                )
            )
            async with asyncio.timeout(5):
                while True:
                    response = json.loads(await connection.recv())
                    if response.get("id") != request_id:
                        continue
                    if error := response.get("error"):
                        reason = error.get("message")
                        raise BrowserSetupError(f"Cannot load the history extension: {reason}")
                    return response["result"]["id"]

    try:
        loaded_id = asyncio.run(load())
    except BrowserSetupError:
        raise
    except (KeyError, OSError, TypeError, ValueError, TimeoutError, websockets.WebSocketException) as exc:
        raise BrowserSetupError(f"Cannot load the history extension into the dedicated Chrome: {exc}") from exc
    if loaded_id != extension_id():
        raise BrowserSetupError(f"The history extension ID does not match: {loaded_id}")


def _start(*, history_timeout: float) -> dict:
    profile = profile_directory()
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        os.chmod(profile, 0o700)
    try:
        executable = platforms.current().chrome_executable()
    except RuntimeError as exc:
        raise BrowserSetupError(str(exc)) from exc
    # 動いている時は錠を取らない。止まっている時は、同時の呼び出しのうち一つだけが起動する。
    if endpoint(profile) is None or not history_bridge.available():
        try:
            with FileLock(profile / ".start.lock", timeout=40, mode=0o600):
                _launch(executable, profile, history_timeout)
        except Timeout as exc:
            raise BrowserSetupError("Another KiteRecall command is still starting the dedicated Chrome") from exc
    return {
        "profile": str(profile),
        "chrome": str(executable),
        "extension_directory": str(extension_directory()),
        "extension_id": extension_id(),
        "browser_running": True,
        "history_connected": history_bridge.available(),
    }


def _launch(executable: Path, profile: Path, history_timeout: float) -> None:
    address = endpoint(profile)
    if address is None:
        command = [
            str(executable),
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=0",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            "about:blank",
        ]
        try:
            platforms.current().launch_detached(command, window=True)
        except (OSError, RuntimeError) as exc:
            raise BrowserSetupError(f"Cannot start the dedicated KiteRecall Chrome: {exc}") from exc
        deadline = time.monotonic() + 15
        while address is None and time.monotonic() < deadline:
            time.sleep(0.1)
            address = endpoint(profile)
        if address is None:
            raise BrowserSetupError("Cannot start the dedicated KiteRecall Chrome")
    if not history_bridge.available():
        _load_extension(address)
    deadline = time.monotonic() + history_timeout
    while not history_bridge.available() and time.monotonic() < deadline:
        time.sleep(0.1)


def prepare(*, history_timeout: float = 15) -> dict:
    """専用Chrome → 履歴拡張の接続 → KiteTab中継の順にそろえる。"""
    result = _start(history_timeout=history_timeout)
    if not result["history_connected"]:
        raise BrowserSetupError("The history extension did not connect to the Native Messaging host")
    relay.ensure(profile_directory())
    return {**result, "relay_running": True}


def ready() -> bool:
    """専用Chrome・履歴接続・中継がそろっている。"""
    return endpoint(profile_directory()) is not None and history_bridge.available() and relay.running()


def status() -> dict:
    try:
        executable = str(platforms.current().chrome_executable())
    except RuntimeError:
        executable = None
    return {
        "profile": str(profile_directory()),
        "chrome": executable,
        "extension_directory": str(extension_directory()),
        "extension_id": extension_id(),
        "browser_running": endpoint(profile_directory()) is not None,
        "history_connected": history_bridge.available(),
        "relay_running": relay.running(),
    }
