import asyncio
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

import websockets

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
        raise BrowserSetupError(f"専用Chromeの拡張読込口を確認できませんでした: {exc}") from exc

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
                        raise BrowserSetupError(f"専用Chromeへ履歴拡張を読み込めませんでした: {error.get('message')}")
                    return response["result"]["id"]

    try:
        loaded_id = asyncio.run(load())
    except BrowserSetupError:
        raise
    except (KeyError, OSError, TypeError, ValueError, TimeoutError, websockets.WebSocketException) as exc:
        raise BrowserSetupError(f"専用Chromeへ履歴拡張を読み込めませんでした: {exc}") from exc
    if loaded_id != extension_id():
        raise BrowserSetupError(f"専用Chromeの履歴拡張IDが一致しません: {loaded_id}")


def _start(*, history_timeout: float) -> dict:
    profile = profile_directory()
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        os.chmod(profile, 0o700)
    try:
        executable = platforms.current().chrome_executable()
    except RuntimeError as exc:
        raise BrowserSetupError(str(exc)) from exc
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
            raise BrowserSetupError(f"KiteRecall専用Chromeを起動できませんでした: {exc}") from exc
        deadline = time.monotonic() + 15
        while address is None and time.monotonic() < deadline:
            time.sleep(0.1)
            address = endpoint(profile)
        if address is None:
            raise BrowserSetupError("KiteRecall専用Chromeを起動できませんでした")
    if not history_bridge.available():
        _load_extension(address)
    deadline = time.monotonic() + history_timeout
    while not history_bridge.available() and time.monotonic() < deadline:
        time.sleep(0.1)
    return {
        "profile": str(profile),
        "chrome": str(executable),
        "extension_directory": str(extension_directory()),
        "extension_id": extension_id(),
        "browser_running": True,
        "history_connected": history_bridge.available(),
    }


def prepare(*, history_timeout: float = 15) -> dict:
    """専用Chrome → 履歴拡張の接続 → KiteTab中継の順にそろえる。"""
    result = _start(history_timeout=history_timeout)
    if not result["history_connected"]:
        raise BrowserSetupError("専用Chromeの履歴拡張がNative Messaging hostへ接続しませんでした")
    relay.ensure(profile_directory())
    return {**result, "relay_running": True}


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
