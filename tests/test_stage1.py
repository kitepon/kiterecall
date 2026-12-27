"""Stage-1 の使い勝手の修正（伏せ字・引数の扱い・設定の失敗・MCP中継）。"""

import io
import json
import sys
from pathlib import Path

import pytest

from kiterecall import cli, mcp_stdio, phonebook, platforms, runner, settings, typesafe


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("口座1234567", "口座[NUM]"),
        ("請求額123456円", "請求額[NUM]円"),
        ("9,800円 12,345円", "[NUM]円 [NUM]円"),
        ("1,000,000円", "[NUM]円"),
        ("4111-1111-1111-1234", "[NUM]"),
        ("090-1234-5678 〒100-0001", "[NUM] 〒[NUM]"),
        ("PIN 4829 下4桁4242", "PIN [NUM] 下[NUM]桁[NUM]"),
        ("口座１２３４５６７", "口座[NUM]"),
        ("2026/12/26 19:00", "[NUM]"),
        ("Page 1. Next", "Page [NUM]. Next"),
        ("user@example.com連絡先", "[EMAIL]連絡先"),
        ("連絡先user@example.co.jpへ", "連絡先[EMAIL]へ"),
    ],
)
def test_mask(text, masked):
    assert typesafe._mask(text) == masked


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://user:secret@Example.com/a?token=1", "example.com/a"),
        ("https://u:p@example.com:443", "example.com/"),
        ("http://u@[::1]:8080/x", "[::1]:8080/x"),
        ("https://example.com:99999/x", "example.com/x"),
    ],
)
def test_display_url_has_no_userinfo(url, shown):
    assert typesafe._display_url(url) == shown


@pytest.fixture
def data(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    return tmp_path / "data"


def run(monkeypatch, capsys, *argv: str) -> tuple[int, str]:
    monkeypatch.setattr(sys, "argv", ["kiterecall", *argv])
    # Windows の prepare_process は UTF-8 で CLI を起動し直すので、capsys と monkeypatch が届かなくなる。
    monkeypatch.setattr(platforms.current(), "prepare_process", lambda: None)
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
        raise SystemExit(0)
    return exit_info.value.code, capsys.readouterr().out


@pytest.mark.parametrize("argv", [("mcp", "--help"), ("mcp", "-h"), ("mcp", "--version"), ("ab", "--help"),
                                  ("ab", "snapshot", "-h"), ("ab", "-V")])
def test_help_and_version_start_nothing(data, monkeypatch, capsys, argv):
    for name in ("ensure", "kitetab"):
        monkeypatch.setattr(cli.relay, name, lambda *a: pytest.fail("started the relay"))
    monkeypatch.setattr(cli.browser, "prepare", lambda: pytest.fail("started Chrome"))
    code, out = run(monkeypatch, capsys, *argv)
    assert code == 0 and "kiterecall" in out
    assert list(data.iterdir()) == []


@pytest.mark.parametrize(
    "content", ["{", "{}", "[]", '{"typesafe_env": "/no/such/file"}', b"\xff\xfe"]
)
def test_broken_settings_are_json_errors(data, monkeypatch, capsys, content):
    path = data / "settings.json"
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    code, out = run(monkeypatch, capsys, "open", "goal")
    error = json.loads(out)
    assert code == 1 and error["code"] == "BrowserSetupError"
    assert "kiterecall install --typesafe-env" in error["message"]


def test_install_checks_everything_before_moving_data(data, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(cli.migrate, "move_data_dir", lambda: pytest.fail("moved data"))
    empty = tmp_path / "typo.env"
    empty.write_text("TYPESAFE_APIKEY=x\n", encoding="utf-8")
    code, out = run(monkeypatch, capsys, "install", "--typesafe-env", str(empty))
    assert code == 1 and "TYPESAFE_ANSWER_COMMAND" in json.loads(out)["message"]
    code, out = run(monkeypatch, capsys, "install")
    assert code == 1 and "--typesafe-env" in json.loads(out)["message"]
    good = tmp_path / "good.env"
    good.write_text("TYPESAFE_API_KEY=x\n", encoding="utf-8")
    monkeypatch.setattr(cli, "project_root", lambda: tmp_path / "no-checkout")
    code, out = run(monkeypatch, capsys, "install", "--typesafe-env", str(good))
    assert code == 1 and "uv sync --locked" in json.loads(out)["message"]


def test_known_env_path_reads_current_then_legacy_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("KITERECALL_HOME", raising=False)
    system = platforms.current()
    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "new")
    monkeypatch.setattr(system, "legacy_data_dir", lambda: tmp_path / "old")
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "settings.json").write_text('{"typesafe_env": "/legacy.env"}', encoding="utf-8")
    assert settings.known_env_path() == Path("/legacy.env")
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "settings.json").write_text('{"typesafe_env": "/current.env"}', encoding="utf-8")
    assert settings.known_env_path() == Path("/current.env")


def test_forget_matches_the_saved_url(tmp_path):
    book = tmp_path / "bookmarks.json"
    phonebook.remember("goal", "https://example.com/", "title", book)
    assert phonebook.forget("HTTPS://Example.com", book) == 1


# 子は受けた行をそのまま返すので、何が転送されたかが分かる。
ECHO = [sys.executable, "-u", "-c", "import sys\nfor line in sys.stdin: sys.stdout.write(line)"]


def proxy(monkeypatch, tmp_path, messages, ready, prepare):
    source = tmp_path / "in"
    source.write_text("".join(json.dumps(m) + "\n" for m in messages), encoding="utf-8")
    output = io.BytesIO()
    with open(source, "rb") as handle:
        monkeypatch.setattr(sys, "stdin", handle)
        monkeypatch.setattr(sys, "stdout", type("Out", (), {"buffer": output})())
        assert mcp_stdio.serve(ECHO, None, ready, prepare) == 0
    monkeypatch.undo()
    return [json.loads(line) for line in output.getvalue().splitlines()]


def test_mcp_prepares_only_for_tool_calls(monkeypatch, tmp_path):
    prepared = []
    listing = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call"}
    assert proxy(monkeypatch, tmp_path, [listing], lambda: False, lambda: prepared.append(1)) == [listing]
    assert prepared == []
    assert proxy(monkeypatch, tmp_path, [call], lambda: False, lambda: prepared.append(1)) == [call]
    assert prepared == [1]


def test_mcp_answers_a_tool_call_that_cannot_be_prepared(monkeypatch, tmp_path):
    def fail():
        raise platforms.BrowserSetupError("no desktop session")

    listing = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call"}
    error = {"jsonrpc": "2.0", "id": 2,
             "result": {"isError": True, "content": [{"type": "text", "text": "no desktop session"}]}}
    assert proxy(monkeypatch, tmp_path, [call], lambda: False, fail) == [error]
    mixed = proxy(monkeypatch, tmp_path, [[listing, call]], lambda: False, fail)
    assert error in mixed and [listing] in mixed


@pytest.mark.parametrize(
    "content",
    [b'[{"goal": "g", "url": "http://[x/"}]', "日本語".encode("cp932"), b"{"]
    + [
        f'[{{"goal": "g", "url": "https://example.com/", "{key}": {value}}}]'.encode()
        for key in ("title", "useful_at")
        for value in ("123", "null", "true", "[]")
    ],
)
def test_an_unreadable_phonebook_is_a_json_error(tmp_path, monkeypatch, capsys, content):
    (tmp_path / ".git").mkdir()
    (tmp_path / "kiterecall").mkdir()
    (tmp_path / "kiterecall" / "bookmarks.json").write_bytes(content)
    monkeypatch.chdir(tmp_path)
    code, out = run(monkeypatch, capsys, "list")
    assert code == 1 and json.loads(out)["code"] == "PhonebookError"


def test_a_lone_surrogate_is_a_json_error(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_run", lambda args: "\udcff".encode("utf-8"))
    code, out = run(monkeypatch, capsys, "status")
    assert code == 1 and json.loads(out)["code"] == "UnicodeEncodeError"


def test_a_non_utf8_skill_does_not_stop_the_harness_commands(tmp_path, monkeypatch, capsys):
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    skill = tmp_path / ".claude" / "skills" / "kiterecall" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_bytes("自作のスキル".encode("cp932"))
    assert cli.harnesses.status()["claude"]["installed"] is False
    assert cli.harnesses.uninstall() == []
    with pytest.raises(cli.harnesses.HarnessError):
        cli.harnesses.install(["claude"])


@pytest.mark.parametrize(
    "argv",
    [
        ("forget", "http://x/\udcff"),
        ("harness", "install", "\udcff"),
        ("open", "\udcff"),
        ("keep", "g", "http://x/\udcff"),
    ],
)
def test_a_lone_surrogate_argument_is_a_json_error(tmp_path, monkeypatch, capsys, argv):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    code, out = run(monkeypatch, capsys, *argv)
    assert json.loads(out)
    assert code in (0, 1)


def test_a_goal_that_is_not_utf8_fails_before_the_judge(monkeypatch):
    with pytest.raises(UnicodeEncodeError):
        runner._goal("\udcff")
