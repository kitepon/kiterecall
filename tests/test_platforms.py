import os

import pytest

from kiterecall.platforms import linux, macos, windows

OS_CONTRACT = {
    "data_dir",
    "manifest_dir",
    "host_executable",
    "register_host",
    "prepare_process",
    "legacy_data_dir",
    "unregister_host",
    "chrome_executable",
    "launch_detached",
    "serve",
    "ask",
}


def test_every_os_adapter_fills_the_same_contract():
    for module in (linux, macos, windows):
        missing = {name for name in OS_CONTRACT if not callable(getattr(module, name, None))}
        assert not missing, (module.__name__, missing)


@pytest.mark.skipif(os.name == "nt", reason="Linuxの起動経路はPOSIXの端末で確かめる")
def test_linux_launch_uses_the_session_of_the_logged_in_user(monkeypatch):
    launched = []
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("PATH", "/opt/node/bin")
    monkeypatch.delenv("KITERECALL_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(linux.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(linux, "_user_manager_environment", lambda environment: {"DISPLAY"})
    monkeypatch.setattr(linux.subprocess, "Popen", lambda command, **options: launched.append(command))
    systemd = ["systemd-run", "--user", "--collect", "--quiet", "--setenv=PATH=/opt/node/bin", "--"]
    linux.launch_detached(["/usr/bin/google-chrome"], window=True)
    assert launched == [[*systemd, "/usr/bin/google-chrome"]]

    # 画面が無くても中継は起動する。Chromeは起動できない。
    launched.clear()
    monkeypatch.setattr(linux, "_user_manager_environment", lambda environment: set())
    linux.launch_detached(["kitetab", "relay"], window=False)
    assert launched == [[*systemd, "kitetab", "relay"]]
    with pytest.raises(RuntimeError, match="画面のセッション"):
        linux.launch_detached(["/usr/bin/google-chrome"], window=True)


@pytest.mark.skipif(os.name != "nt", reason="Windowsの起動経路はWindowsの端末で確かめる")
def test_windows_processes_are_created_outside_the_caller(monkeypatch):
    calls = []

    class Completed:
        returncode = 0

    def run(command, **options):
        calls.append((options["env"]["KITERECALL_LAUNCH"], "ShowWindow" in command[-1]))
        return Completed()

    monkeypatch.setattr(windows.subprocess, "run", run)
    monkeypatch.setattr(windows.subprocess, "Popen", lambda *args, **options: pytest.fail("直接起動した"))
    windows.launch_detached([r"C:\Program Files\chrome.exe", "--user-data-dir=C:\\p q"], window=True)
    windows.launch_detached([r"C:\a b\kitetab.cmd", "relay"], window=False)
    assert calls == [
        ('"C:\\Program Files\\chrome.exe" "--user-data-dir=C:\\p q"', False),
        ('cmd.exe /d /s /c ""C:\\a b\\kitetab.cmd" relay"', True),
    ]
