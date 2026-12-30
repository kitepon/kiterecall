"""共有の中継の起動と本人確認、install / uninstall / status。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from kiterecall import cli, paths, platforms, relay

KEY = "ab" * 32


def _state(url: str = "ws://127.0.0.1:1/devtools/browser", **extra) -> str:
    return json.dumps({"url": url, "token": "t", **extra})


def _kitetab_prints(monkeypatch, result) -> list:
    """``kitetab --version`` の返事を差し替える。例外を渡すと、その失敗になる。"""
    calls = []

    def run(line, text, timeout, env=None):
        calls.append((line, timeout, env))
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(relay.platforms.current(), "run_bounded", run)
    return calls


@pytest.fixture
def launched(monkeypatch) -> list:
    """中継の起動を記録する。起動した中継は接続先ファイルを書き、応答する。"""
    commands = []

    def launch(command):
        commands.append(command)
        relay.state_file().write_text(_state(proofKey=KEY, version="0.1.3"), encoding="utf-8")

    monkeypatch.setattr(relay.platforms.current(), "launch_detached", launch)
    monkeypatch.setattr(relay, "running", lambda: bool(commands))
    monkeypatch.setattr(relay, "kitetab", lambda: "/usr/bin/kitetab")
    monkeypatch.setattr(relay, "_port_free", lambda port: True)
    _kitetab_prints(monkeypatch, "0.1.3\n")
    return commands


@pytest.mark.parametrize("free, port", [(True, "9223"), (False, "0")])
def test_relay_starts_once_on_the_everyday_chrome(launched, monkeypatch, free, port):
    monkeypatch.setattr(relay, "_port_free", lambda candidate: free)
    relay.ensure()
    relay.ensure()
    assert launched == [[
        "/usr/bin/kitetab", "relay", "--user-data-dir", str(paths.chrome_user_data_dir()),
        "--state-file", str(relay.state_file()), "--port", port,
    ]]


def test_state_file_and_chrome_dir_follow_the_environment(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("KITETAB_STATE_FILE")
    monkeypatch.delenv("KITETAB_CHROME_DIR")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    assert relay.state_file() == tmp_path / ".config" / "kitetab" / "endpoint"
    monkeypatch.setenv("KITETAB_STATE_FILE", "~/e")
    monkeypatch.setenv("KITETAB_CHROME_DIR", "~/c")
    assert (relay.state_file(), paths.chrome_user_data_dir()) == (tmp_path / "e", tmp_path / "c")
    for bad in ("", "relative/path"):
        monkeypatch.setenv("KITETAB_STATE_FILE", bad)
        monkeypatch.setenv("KITETAB_CHROME_DIR", bad)
        with pytest.raises(platforms.BrowserSetupError, match="KITETAB_STATE_FILE"):
            relay.state_file()
        with pytest.raises(platforms.BrowserSetupError, match="KITETAB_CHROME_DIR"):
            paths.chrome_user_data_dir()


@pytest.mark.skipif(sys.platform != "linux", reason="chromium への切り替えはLinuxの場所")
def test_linux_falls_back_to_chromium(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("KITETAB_CHROME_DIR")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert paths.chrome_user_data_dir() == tmp_path / "google-chrome"
    (tmp_path / "chromium").mkdir()
    assert paths.chrome_user_data_dir() == tmp_path / "chromium"


def test_relay_without_kitetab_says_how_to_install(monkeypatch):
    monkeypatch.setattr(relay.platforms, "find_program", lambda name: None)
    with pytest.raises(platforms.BrowserSetupError, match="npm install -g kitetab"):
        relay.ensure()


OLD = [_state(), _state(proofKey=KEY), _state(proofKey=KEY, version="0.1.2")]


@pytest.mark.parametrize(
    "content, asked", [*((state, 1) for state in OLD), (_state(proofKey=KEY, version="0.1.3"), 0), ("{", 0)]
)
def test_only_an_older_relay_is_asked_to_stop_before_a_start(launched, monkeypatch, content, asked):
    stopped = []
    monkeypatch.setattr(relay, "_shutdown_unverified", stopped.append)
    relay.state_file().parent.mkdir(parents=True)
    relay.state_file().write_text(content, encoding="utf-8")
    relay.ensure()
    assert len(stopped) == asked and len(launched) == 1


@pytest.mark.parametrize("written", OLD)
def test_an_older_kitetab_is_stopped_and_named(launched, monkeypatch, written):
    stopped = []
    monkeypatch.setattr(relay, "_shutdown_unverified", stopped.append)
    monkeypatch.setattr(relay, "running", lambda: False)
    monkeypatch.setattr(relay.platforms.current(), "launch_detached",
                        lambda command: relay.state_file().write_text(written, encoding="utf-8"))
    with pytest.raises(platforms.BrowserSetupError, match=r"kitetab 0\.1\.3 or newer"):
        relay.ensure()
    assert len(stopped) == 1 and not relay.state_file().exists()


@pytest.mark.parametrize("result, message", [
    ("0.1.2\n", r"kitetab 0\.1\.3 or newer"),
    (subprocess.CalledProcessError(64, "kitetab"), r"kitetab 0\.1\.3 or newer"),
    (subprocess.CalledProcessError(1, "kitetab"), "Cannot start the KiteTab relay"),
    (subprocess.TimeoutExpired("kitetab", 5), "Cannot start the KiteTab relay"),
    (OSError("spawn"), "Cannot start the KiteTab relay"),
    ("something else", "Cannot start the KiteTab relay"),
])
def test_an_older_relay_is_left_running_when_the_installed_kitetab_cannot_replace_it(
    launched, monkeypatch, result, message
):
    stopped = []
    monkeypatch.setattr(relay, "_shutdown_unverified", stopped.append)
    _kitetab_prints(monkeypatch, result)
    relay.state_file().parent.mkdir(parents=True)
    relay.state_file().write_text(OLD[2], encoding="utf-8")
    with pytest.raises(platforms.BrowserSetupError, match=message):
        relay.ensure()
    assert stopped == [] and launched == [] and relay.state_file().read_text(encoding="utf-8") == OLD[2]


def test_a_two_digit_patch_version_is_newer_and_the_check_gets_no_judge_keys(launched, monkeypatch):
    stopped = []
    monkeypatch.setattr(relay, "_shutdown_unverified", stopped.append)
    monkeypatch.setenv("TYPESAFE_API_KEY", "secret")
    calls = _kitetab_prints(monkeypatch, "0.1.10\n")
    relay.state_file().parent.mkdir(parents=True)
    relay.state_file().write_text(OLD[2], encoding="utf-8")
    relay.ensure()
    assert len(stopped) == 1 and len(launched) == 1
    [(line, timeout, env)] = calls
    assert timeout == 5 and "TYPESAFE_API_KEY" not in env
    assert relay._usable(json.loads(_state(proofKey=KEY, version="0.1.10")))


def _run(monkeypatch, capsys, *argv: str) -> dict:
    monkeypatch.setattr(cli.platforms.current(), "prepare_process", lambda: None)
    monkeypatch.setattr(sys, "argv", ["kiterecall", *argv])
    cli.main()
    return json.loads(capsys.readouterr().out)


def test_install_status_and_uninstall_leave_chrome_and_the_shared_relay(tmp_path: Path, monkeypatch, capsys):
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    stopped = []
    monkeypatch.setattr(relay, "_shutdown_unverified", stopped.append)
    relay.state_file().parent.mkdir(parents=True)
    relay.state_file().write_text(_state(), encoding="utf-8")
    data = paths.data_dir()
    (data / "relay").mkdir(parents=True)
    (data / "relay" / "endpoint").write_text(_state("ws://127.0.0.1:2/devtools/browser"), encoding="utf-8")
    env_file = tmp_path / "typesafe.env"
    env_file.write_text("TYPESAFE_API_KEY=x\n", encoding="utf-8")

    installed = _run(monkeypatch, capsys, "install", "--typesafe-env", str(env_file))
    assert installed["status"] == "installed" and set(installed) == {"status", "settings", "browser"}
    assert set(installed["browser"]) == {
        "chrome_user_data_dir", "profile", "history_readable", "remote_debugging_enabled",
        "relay_state_file", "relay_running",
    }
    assert [state["url"][-18:] for state in stopped] == ["2/devtools/browser"] and not (data / "relay").exists()
    assert _run(monkeypatch, capsys, "status")["browser"]["history_readable"] is False

    cli.harnesses.install(["claude"])
    report = _run(monkeypatch, capsys, "uninstall")
    kept = f"project phonebooks in {data / 'phonebooks'}"
    assert report["kept"] == ["everyday Chrome and shared KiteTab relay", kept]
    assert len(report["removed_skills"]) == 1 and not (data / "settings.json").exists()
    assert relay.state_file().is_file() and len(stopped) == 1


@pytest.mark.parametrize("command", ["mcp", "ab"])
def test_operation_tools_get_the_shared_relay_without_judge_keys(monkeypatch, command):
    steps = []
    monkeypatch.setenv("TYPESAFE_API_KEY", "secret")
    monkeypatch.setattr(cli.settings, "require_installed", lambda: None)
    monkeypatch.setattr(cli.relay, "ensure", lambda: steps.append("ensure"))
    monkeypatch.setattr(cli.relay, "kitetab", lambda: "/usr/bin/kitetab")

    def start(line, env, *rest):
        steps.append((env["KITETAB_STATE_FILE"], "TYPESAFE_API_KEY" in env, rest))
        return 0 if rest else type("Done", (), {"returncode": 0})()

    monkeypatch.setattr(cli.mcp_stdio, "serve", start)
    monkeypatch.setattr(cli.subprocess, "run", lambda line, env: start(line, env))
    assert cli._operate(command, []) == 0
    rest = (cli.relay.running, cli.relay.ensure) if command == "mcp" else ()
    assert steps == ["ensure", (str(cli.relay.state_file()), False, rest)]


@pytest.mark.parametrize("content", [None, _state(proofKey=KEY, version="0.1.3")])
def test_kitetab_1_starts_no_relay_and_keeps_the_endpoint_file(launched, monkeypatch, content):
    _kitetab_prints(monkeypatch, "1.0.0\n")
    if content:
        relay.state_file().parent.mkdir(parents=True)
        relay.state_file().write_text(content, encoding="utf-8")
    with pytest.raises(platforms.BrowserSetupError, match="KiteTab extension"):
        relay.ensure()
    assert not launched
    assert not content or relay.state_file().read_text(encoding="utf-8") == content


@pytest.mark.parametrize("extra", [{"proofKey": KEY, "version": "1.0.0"}, {}])
def test_a_dead_extension_host_file_is_never_deleted_or_replaced(launched, monkeypatch, extra):
    """入っている kitetab が0.xでも、拡張機能のホストの接続先には触れない。"""
    stopped = []
    monkeypatch.setattr(relay, "_shutdown_unverified", stopped.append)
    relay.state_file().parent.mkdir(parents=True)
    content = _state(mode="extension", **extra)
    relay.state_file().write_text(content, encoding="utf-8")
    with pytest.raises(platforms.BrowserSetupError, match="KiteTab extension"):
        relay.ensure()
    assert (launched, stopped, relay.state_file().read_text(encoding="utf-8")) == ([], [], content)
