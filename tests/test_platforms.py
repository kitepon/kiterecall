import json
import os
import select
import signal
import subprocess
import sys
import time

import pytest

from kiterecall import platforms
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
    "program_suffixes",
    "split_command",
    "command_line",
    "run_bounded",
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
    monkeypatch.setattr(linux, "find_program", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(linux, "_user_manager_environment", lambda systemctl, environment: {"DISPLAY"})
    monkeypatch.setattr(linux.subprocess, "Popen", lambda command, **options: launched.append(command))
    systemd = ["/usr/bin/systemd-run", "--user", "--collect", "--quiet", "--setenv=PATH=/opt/node/bin", "--"]
    linux.launch_detached(["/usr/bin/google-chrome"], window=True)
    assert launched == [[*systemd, "/usr/bin/google-chrome"]]

    # 画面が無くても中継は起動する。Chromeは起動できない。
    launched.clear()
    monkeypatch.setattr(linux, "_user_manager_environment", lambda systemctl, environment: set())
    linux.launch_detached(["kitetab", "relay"], window=False)
    assert launched == [[*systemd, "kitetab", "relay"]]
    with pytest.raises(RuntimeError, match="desktop session"):
        linux.launch_detached(["/usr/bin/google-chrome"], window=True)


def test_windows_processes_are_created_outside_the_caller(monkeypatch):
    calls = []

    class Completed:
        returncode = 0

    def run(command, **options):
        calls.append((command, options["env"]))
        return Completed()

    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    monkeypatch.setenv("TYPESAFE_API_KEY", "secret")
    monkeypatch.setenv("typesafe_answer_command", "helper")
    monkeypatch.setenv("NoDefaultCurrentDirectoryInExePath", "1")
    monkeypatch.setattr(windows.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(windows.subprocess, "run", run)
    monkeypatch.setattr(windows.subprocess, "Popen", lambda *args, **options: pytest.fail("直接起動した"))
    windows.launch_detached([r"C:\Program Files\chrome.exe", r"--user-data-dir=C:\p q"], window=True)
    windows.launch_detached([r"C:\a&b\kitetab.cmd", "relay"], window=False)
    assert [env["KITERECALL_LAUNCH"] for _, env in calls] == [
        r'"C:\Program Files\chrome.exe" "--user-data-dir=C:\p q"',
        r'"C:\Windows\System32\cmd.exe" /d /e:on /v:off /s /c ""C:\a&b\kitetab.cmd" relay"',
    ]
    for command, env in calls:
        assert command[0] == r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        assert "EnvironmentVariables=$e" in command[-1] and "CurrentDirectory" in command[-1]
        # Windows の os.environ はキーを大文字にするので、名前の大小を区別せずに確かめる。
        names = {name.upper(): value for name, value in env.items()}
        assert names["NODEFAULTCURRENTDIRECTORYINEXEPATH"] == "1"
        assert not any(name.startswith("TYPESAFE_") for name in names)
    assert ["ShowWindow" in command[-1] for command, _ in calls] == [False, True]


def test_windows_batch_arguments_cannot_split_or_expand():
    assert windows.command_line([r"C:\node.exe", "a&b"]) == [r"C:\node.exe", "a&b"]
    line = windows.command_line([r"C:\n\kitetab.cmd", "plain", r"C:\x&y%PATH%", "d i r\\"])
    assert line.endswith(r'/s /c "C:\n\kitetab.cmd plain "C:\x&y%%cd:~,%PATH%%cd:~,%" "d i r\\""')


@pytest.mark.skipif(os.name != "nt", reason="cmd.exe の読み方はWindowsの端末で確かめる")
def test_windows_shim_receives_arguments_unchanged(tmp_path):
    folder = tmp_path / "a&b %PATH%"
    folder.mkdir()
    shim = folder / "echo.cmd"
    shim.write_text(f'@"{sys.executable}" -c "import json,sys; print(json.dumps(sys.argv[1:]))" %*\n')
    arguments = ["plain", "x&y", "%PATH%", "d i r"]
    done = subprocess.run(windows.command_line([str(shim), *arguments]), capture_output=True, text=True, check=True)
    assert json.loads(done.stdout) == arguments


@pytest.mark.parametrize("system", [linux, windows])
def test_programs_are_never_taken_from_the_current_directory(tmp_path, monkeypatch, system):
    project, tools = tmp_path / "project", tmp_path / "tools"
    names = ("kitetab", "kitetab.cmd", "kitetab.exe", "cmd.exe", "powershell.exe")
    for directory in (project, tools):
        directory.mkdir()
    for name in names:
        (project / name).touch(mode=0o755)
    monkeypatch.chdir(project)
    monkeypatch.setattr(platforms, "current", lambda: system)
    monkeypatch.setenv("PATHEXT", ".exe;.cmd")
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    entries = ["", ".", str(project), f'"{project}"', "relative"]
    monkeypatch.setenv("PATH", os.pathsep.join(entries))
    for name in ("kitetab", "cmd.exe", "powershell.exe"):
        assert platforms.find_program(name) is None
    assert windows.system32("cmd.exe") == r"C:\Windows\System32\cmd.exe"
    wanted = tools / ("kitetab.cmd" if system is windows else "kitetab")
    wanted.touch(mode=0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([*entries, f'"{tools}"']))
    assert platforms.find_program("kitetab") == str(wanted)


@pytest.mark.parametrize("interrupted", [False, True])
def test_a_stopped_command_takes_its_grandchildren_with_it(tmp_path, monkeypatch, interrupted):
    beat = tmp_path / "beat"
    grandchild = tmp_path / "grandchild.py"
    grandchild.write_text(
        "import sys, time\n"
        "for _ in range(600):\n"
        "    open(sys.argv[1], 'a').write('.'); time.sleep(0.05)\n"
    )
    child = tmp_path / "child.py"
    child.write_text(
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, sys.argv[1], sys.argv[2]])\n"
        "time.sleep(30)\n"
    )
    command = [sys.executable, str(child), str(grandchild), str(beat)]
    raised = subprocess.TimeoutExpired
    if interrupted:
        raised = KeyboardInterrupt
        communicate = subprocess.Popen.communicate

        def interrupt(process, *args, **kwargs):
            monkeypatch.setattr(subprocess.Popen, "communicate", communicate)
            while not beat.exists():
                time.sleep(0.05)
            raise KeyboardInterrupt

        monkeypatch.setattr(subprocess.Popen, "communicate", interrupt)
    started = time.monotonic()
    with pytest.raises(raised):
        platforms.current().run_bounded(command, "", 2)
    assert time.monotonic() - started < 8
    size = beat.stat().st_size
    time.sleep(0.5)
    assert beat.stat().st_size == size


def _answer_driver(tmp_path, command: list[str], terminal: int | None = None) -> subprocess.Popen:
    """``run_bounded`` を呼ぶCLIの代わり。専用のグループで起動し、``terminal`` があれば制御端末にする。"""
    driver = tmp_path / "driver.py"
    driver.write_text(
        "import fcntl, json, sys, termios\n"
        "from kiterecall import platforms\n"
        "if sys.argv[2] == 'tty': fcntl.ioctl(0, termios.TIOCSCTTY, 0)\n"
        "open(sys.argv[3], 'w').write(platforms.current().run_bounded(json.loads(sys.argv[1]), '', 20))\n"
    )
    streams = {} if terminal is None else {"stdin": terminal, "stdout": terminal, "stderr": terminal}
    mode = "plain" if terminal is None else "tty"
    return subprocess.Popen(
        [sys.executable, str(driver), json.dumps(command), mode, str(tmp_path / "answer")],
        start_new_session=True, **streams,
    )


@pytest.mark.skipif(os.name == "nt", reason="端末とプロセスグループはPOSIXの端末で確かめる")
def test_the_answer_command_can_prompt_on_the_terminal(tmp_path):
    main, terminal = os.openpty()
    try:
        driver = _answer_driver(tmp_path, ["sh", "-c", "read secret </dev/tty && echo got-$secret"], terminal)
        os.write(main, b"word\n")
        # macOSは端末の出力（入力の写し）が読まれるまで、セッションリーダーを終了させない。
        deadline = time.monotonic() + 15
        while driver.poll() is None:
            assert time.monotonic() < deadline
            if select.select([main], [], [], 0.05)[0]:
                os.read(main, 1024)
        assert driver.returncode == 0
        assert (tmp_path / "answer").read_text() == "got-word\n"
    finally:
        os.close(main)
        os.close(terminal)


@pytest.mark.skipif(os.name == "nt", reason="端末とプロセスグループはPOSIXの端末で確かめる")
@pytest.mark.parametrize("stop", ["SIGTERM", "SIGKILL", "terminal closed"])
def test_stopping_the_caller_stops_the_answer_command(tmp_path, stop):
    beat = tmp_path / "beat"
    command = ["sh", "-c", f"(while :; do echo . >> '{beat}'; sleep 0.05; done) & wait"]
    main, terminal = os.openpty()
    try:
        driver = _answer_driver(tmp_path, command, terminal if stop == "terminal closed" else None)
        deadline = time.monotonic() + 10
        while not beat.exists():
            assert time.monotonic() < deadline
            time.sleep(0.05)
        if stop == "terminal closed":
            os.close(main)
            main = None
        else:
            os.killpg(driver.pid, getattr(signal, stop))
        driver.wait(timeout=10)
        time.sleep(0.3)
        size = beat.stat().st_size
        time.sleep(0.5)
        assert beat.stat().st_size == size
    finally:
        for descriptor in (main, terminal):
            if descriptor is not None:
                os.close(descriptor)


@pytest.mark.skipif(os.name == "nt", reason="psでたどるのはmacOSとLinux")
@pytest.mark.parametrize("ps", [None, "exit 1", "echo unreadable", "sleep 10"])
def test_without_ps_the_direct_child_is_still_stopped(tmp_path, monkeypatch, ps):
    from kiterecall.platforms import posix

    broken = tmp_path / "ps"
    if ps:
        broken.write_text(f"#!/bin/sh\n{ps}\n")
        broken.chmod(0o755)
    monkeypatch.setattr(posix, "find_program", lambda name: str(broken) if ps else None)
    pid = tmp_path / "pid"
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        posix.run_bounded(["sh", "-c", f"echo $$ > '{pid}'; exec sleep 30"], "", 1)
    assert time.monotonic() - started < 6
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


@pytest.mark.skipif(os.name == "nt", reason="psでたどるのはmacOSとLinux")
def test_an_exited_child_is_not_walked(monkeypatch):
    from kiterecall.platforms import posix

    monkeypatch.setattr(posix, "_descendants", lambda root: pytest.fail("終わった子の番号をたどった"))
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        posix.run_bounded(["sh", "-c", "sleep 5 & exit 0"], "", 1)
    assert time.monotonic() - started < 4.5


def test_windows_reexec_does_not_import_from_the_current_directory(monkeypatch):
    calls = []

    def run(command, **options):
        calls.append((command, os.environ.get("NoDefaultCurrentDirectoryInExePath")))
        return subprocess.CompletedProcess(command, 0)

    class Flags:
        utf8_mode = False

    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    monkeypatch.setattr(windows.sys, "flags", Flags)
    monkeypatch.setattr(windows.subprocess, "run", run)
    with pytest.raises(SystemExit):
        windows.prepare_process()
    assert calls[0][0][1:3] == ["-P", "-X"] and calls[0][1] == "1"

    Flags.utf8_mode = True
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath")
    windows.prepare_process()
    assert os.environ["NoDefaultCurrentDirectoryInExePath"] == "1" and len(calls) == 1
