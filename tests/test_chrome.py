import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from kiterecall import browser, history_bridge, install, migrate, relay
from kiterecall.install import extension_directory, extension_id, project_root


def test_extension_loads_from_the_checkout_with_the_same_id(tmp_path: Path, monkeypatch):
    assert extension_directory() == project_root() / "extension"
    assert extension_id() == "ipbfgnnhpnfdfdncpdmcndhpkknfjfgf"

    monkeypatch.setattr(install, "project_root", lambda: tmp_path)
    for broken in (None, "{", '{"name": "x"}', '{"key": "***"}', "[]"):
        if broken is not None:
            (tmp_path / "extension").mkdir(exist_ok=True)
            (tmp_path / "extension" / "manifest.json").write_text(broken, encoding="utf-8")
        with pytest.raises(browser.BrowserSetupError, match="manifest"):
            extension_id()


def test_concurrent_cold_starts_launch_one_chrome(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path))
    launched, running = [], threading.Event()

    def launch(command, window):
        launched.append(command)
        time.sleep(0.2)
        running.set()

    system = browser.platforms.current()
    monkeypatch.setattr(system, "chrome_executable", lambda: "chrome")
    monkeypatch.setattr(system, "launch_detached", launch)
    monkeypatch.setattr(browser, "endpoint", lambda profile: "http://x" if running.is_set() else None)
    monkeypatch.setattr(browser, "_load_extension", lambda address: None)
    monkeypatch.setattr(browser.history_bridge, "available", running.is_set)
    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(lambda _: browser._start(history_timeout=1), range(5)))
    assert len(launched) == 1 and all(result["history_connected"] for result in results)


def _platform(tmp_path: Path, launched: list, state: dict):
    class Platform:
        @staticmethod
        def chrome_executable():
            return tmp_path / "chrome"

        @staticmethod
        def launch_detached(command, window):
            launched.append((command, window))
            state["endpoint"] = "http://127.0.0.1:9333"

    return Platform


def test_prepare_starts_chrome_then_extension_then_relay(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path))
    state, launched, steps = {"endpoint": None}, [], []
    monkeypatch.setattr(browser.platforms, "current", lambda: _platform(tmp_path, launched, state))
    monkeypatch.setattr(browser, "endpoint", lambda profile: state["endpoint"])
    monkeypatch.setattr(browser, "_load_extension", lambda address: steps.append("extension"))
    monkeypatch.setattr(history_bridge, "available", lambda: True)
    monkeypatch.setattr(relay, "ensure", lambda profile: steps.append("relay"))
    result = browser.prepare(history_timeout=0)
    assert result["history_connected"] and result["relay_running"]
    assert f"--user-data-dir={browser.profile_directory()}" in launched[0][0] and launched[0][1] is True
    assert steps == ["relay"]


def test_prepare_reports_missing_native_connection_before_the_relay(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path))
    steps = []
    monkeypatch.setattr(browser.platforms, "current", lambda: _platform(tmp_path, [], {}))
    monkeypatch.setattr(browser, "endpoint", lambda profile: "http://127.0.0.1:9333")
    monkeypatch.setattr(browser, "_load_extension", lambda address: steps.append(address))
    monkeypatch.setattr(history_bridge, "available", lambda: False)
    monkeypatch.setattr(relay, "ensure", lambda profile: pytest.fail("中継を起動した"))
    ticks = iter((0, 16))
    monkeypatch.setattr(browser.time, "monotonic", lambda: next(ticks))
    with pytest.raises(browser.BrowserSetupError, match="Native Messaging host"):
        browser.prepare()
    assert steps == ["http://127.0.0.1:9333"]


@pytest.mark.parametrize("busy, expected", [(False, "9224"), (True, "0")])
def test_relay_starts_detached_on_its_port_or_any_free_one(tmp_path: Path, monkeypatch, busy, expected):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path))
    launched = []
    monkeypatch.setattr(relay.platforms, "current", lambda: _platform(tmp_path, launched, {}))
    monkeypatch.setattr(relay, "running", lambda: bool(launched))
    monkeypatch.setattr(relay, "kitetab", lambda: "/usr/bin/kitetab")
    monkeypatch.setattr(relay, "_port_free", lambda port: not busy)
    relay.ensure(browser.profile_directory())
    command, window = launched[0]
    assert command[:2] == ["/usr/bin/kitetab", "relay"] and command[-2:] == ["--port", expected] and not window
    relay.ensure(browser.profile_directory())
    assert len(launched) == 1


def test_relay_without_kitetab_says_how_to_install(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path))
    monkeypatch.setattr(relay.platforms, "find_program", lambda name: None)
    with pytest.raises(browser.BrowserSetupError, match="npm install -g kitetab"):
        relay.ensure(browser.profile_directory())
    assert relay.stop() is False


@pytest.mark.parametrize("content, port", [
    ('{"url": "ws://127.0.0.1:9301/devtools/browser", "token": "t"}', 9301),
    ('{"url": "ws://127.0.0.1:nope/x", "token": "t"}', relay.DEFAULT_PORT),
    ('{"url": 5, "token": "t"}', relay.DEFAULT_PORT),
    ("{", relay.DEFAULT_PORT),
])
def test_relay_start_drops_the_old_endpoint_and_reuses_its_port(tmp_path: Path, monkeypatch, content, port):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path))
    relay.state_file().parent.mkdir(parents=True)
    relay.state_file().write_text(content, encoding="utf-8")
    launched = []
    monkeypatch.setattr(relay.platforms, "current", lambda: _platform(tmp_path, launched, {}))
    monkeypatch.setattr(relay, "running", lambda: bool(launched))
    monkeypatch.setattr(relay, "kitetab", lambda: "/usr/bin/kitetab")
    monkeypatch.setattr(relay, "_port_free", lambda candidate: True)
    relay.ensure(browser.profile_directory())
    assert launched[0][0][-1] == str(port) and not relay.state_file().exists()


@pytest.fixture
def legacy(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    old, new = tmp_path / "old", tmp_path / "new"

    class Platform:
        @staticmethod
        def data_dir():
            return new

        @staticmethod
        def legacy_data_dir():
            return old

    monkeypatch.delenv("KITERECALL_HOME", raising=False)
    monkeypatch.setattr(migrate.platforms, "current", lambda: Platform)
    monkeypatch.setattr(browser, "endpoint", lambda profile: None)
    return old, new


def test_data_dir_moves_once(legacy):
    old, new = legacy
    assert migrate.move_data_dir() is False and not new.exists()
    (old / "chrome-profile").mkdir(parents=True)
    assert migrate.move_data_dir() is True
    assert (new / "chrome-profile").is_dir() and not old.exists()
    old.mkdir()
    assert migrate.move_data_dir() is False and old.is_dir()


@pytest.mark.skipif(os.name == "nt", reason="SingletonLockはmacOSとLinuxのChromeが置く")
def test_data_dir_stays_while_the_old_chrome_runs(legacy):
    old, new = legacy
    (old / "chrome-profile").mkdir(parents=True)
    lock = old / "chrome-profile" / "SingletonLock"
    lock.symlink_to(f"host-{os.getpid()}")
    with pytest.raises(browser.BrowserSetupError, match="Close the old dedicated Chrome"):
        migrate.move_data_dir()
    assert old.is_dir() and not new.exists()
    lock.unlink()
    lock.symlink_to("host-999999999")
    assert migrate.move_data_dir() is True
