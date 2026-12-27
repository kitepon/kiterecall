"""中継とのやりとりを、本物の通信と本物のコードで確かめる。中継の側だけが偽物。"""

import json
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from websockets.sync.server import serve

from kiterecall import cli, relay, tab

TOKEN = "fake-token"


class FakeRelay:
    """KiteTab中継の公開の入口（_probe と、スコープのCDP）だけをまねる。"""

    def __init__(self):
        self.tabs: dict[str, str] = {}
        self.paths: list[str] = []
        self.evaluated: dict | None = None  # Runtime.evaluate の応答を差し替える
        self.detached: list[str] = []
        self.dialog: str | None = None  # 読取の前に開くダイアログの種類
        self.dismissed: list[dict] = []
        self.closed: list[str] = []
        self.navigate_seconds = 0.0  # サイトが答えるまでの時間

    def handle(self, connection):
        if connection.request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return connection.close(1008)
        path = connection.request.path.removeprefix("/devtools/browser/")
        self.paths.append(path)
        if path.startswith("_probe/"):
            return connection.close(1000)
        held = None  # ダイアログや固まったページで、返事を止めている読取
        for raw in connection:
            message = json.loads(raw)
            session = message.get("sessionId")
            if message["method"] == "Runtime.evaluate" and self.dialog:
                held = message
                if self.dialog != "hung":
                    connection.send(json.dumps({"method": "Page.javascriptDialogOpening", "sessionId": session,
                                                "params": {"type": self.dialog}}))
                continue
            if message["method"] == "Page.navigate":
                time.sleep(self.navigate_seconds)
            result = self.call(message["method"], message["params"], session)
            connection.send(json.dumps({"id": message["id"], "result": result}))
            if message["method"] == "Page.handleJavaScriptDialog":
                self.dismissed.append(message["params"])
                self.dialog = None
                result = self.call(held["method"], held["params"], held.get("sessionId"))
                connection.send(json.dumps({"id": held["id"], "result": result}))

    def call(self, method: str, params: dict, session: str | None) -> dict:
        if method == "Target.createTarget":
            target = f"T{len(self.tabs) + 1}"
            self.tabs[target] = params["url"]
            return {"targetId": target}
        if method == "Target.attachToTarget":
            return {"sessionId": params["targetId"]}
        if method == "Target.getTargets":
            return {"targetInfos": [{"targetId": t, "type": "page", "url": u} for t, u in self.tabs.items()]}
        if method == "Page.navigate":
            self.tabs[session] = params["url"]
        if method == "Target.closeTarget":
            self.closed.append(params["targetId"])
        if method == "Target.detachFromTarget":
            self.detached.append(params["sessionId"])
        if method == "Runtime.evaluate":
            if self.evaluated is not None:
                return self.evaluated
            return {"result": {"value": [self.tabs[session], "Title", "Body text", "complete"]}}
        return {}


@pytest.fixture
def fake(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path / "data"))
    monkeypatch.delenv("KITETAB_SCOPE", raising=False)
    relay_double = FakeRelay()
    with serve(relay_double.handle, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        relay.state_file().parent.mkdir(parents=True)
        url = f"ws://127.0.0.1:{server.socket.getsockname()[1]}/devtools/browser"
        relay.state_file().write_text(json.dumps({"url": url, "token": TOKEN}), encoding="utf-8")
        yield relay_double
        server.shutdown()


def test_open_and_find_a_tab_through_the_relay(fake: FakeRelay):
    target, page = tab.open_page("https://Example.com")
    assert fake.tabs[target] == "https://example.com/"
    assert page == {"url": "https://example.com/", "title": "Title", "text": "Body text"}
    assert tab.find_page("https://example.com") == page
    with pytest.raises(tab.PageError, match="No tab shows"):
        tab.find_page("https://example.com/other")
    assert set(fake.paths) == {"ab-kiterecall"}


@pytest.mark.parametrize(
    ("title", "text", "read"),
    [
        ("Notes \ud83d", "cut \ude00", ("Notes ?", "cut ?")),
        ({}, None, ("", "")),
    ],
)
def test_page_values_are_made_storable(fake: FakeRelay, title, text, read):
    fake.tabs["T1"] = "https://example.com/"
    fake.evaluated = {"result": {"value": ["https://example.com/", title, text, "complete"]}}
    page = tab.find_page("https://example.com")
    assert (page["title"], page["text"]) == read


@pytest.mark.parametrize(
    "reply",
    [
        {"result": {"type": "object"}, "exceptionDetails": {"text": "Uncaught"}},
        {"result": {"type": "object", "value": {}}},
        {"result": {"value": ["https://example.com/", "Title"]}},
        {"result": {"value": [None, "Title", "Body text", "complete"]}},
    ],
)
def test_an_unreadable_page_is_a_page_error_and_detaches(fake: FakeRelay, reply):
    fake.tabs["T1"] = "https://example.com/"
    fake.evaluated = reply
    with pytest.raises(tab.PageError, match="Cannot read the page"):
        tab.find_page("https://example.com")
    assert fake.detached == ["T1"]


def test_an_alert_is_dismissed_and_the_page_opens(fake: FakeRelay):
    fake.dialog = "alert"
    started = time.monotonic()
    _, page = tab.open_page("https://example.com")
    assert page["title"] == "Title" and time.monotonic() - started < 2
    assert fake.dismissed == [{"accept": False}]


@pytest.mark.parametrize("dialog", ["hung", "confirm", "prompt", "beforeunload"])
def test_a_page_that_cannot_be_read_fails_at_the_deadline(fake: FakeRelay, monkeypatch, dialog):
    monkeypatch.setattr(tab, "LOAD_SECONDS", 1)
    fake.dialog = dialog
    started = time.monotonic()
    with pytest.raises(tab.PageError, match=r"within 1 s \(script stuck or dialog open\)"):
        tab.open_page("https://example.com")
    assert time.monotonic() - started < 2
    assert fake.dismissed == [] and fake.closed == ["T1"]


def test_a_site_that_never_answers_is_named_and_its_tab_closed(fake: FakeRelay, monkeypatch):
    monkeypatch.setattr(tab, "NAVIGATE_SECONDS", 0.2)
    fake.navigate_seconds = 0.6
    with pytest.raises(tab.PageError, match=r"Cannot open the page: .*the site did not answer within 0.2 s"):
        tab.open_page("https://example.com")
    assert fake.closed == ["T1"]


def test_a_site_slower_than_the_read_limit_still_opens(fake: FakeRelay, monkeypatch):
    monkeypatch.setattr(tab, "LOAD_SECONDS", 0.2)
    fake.navigate_seconds = 0.6
    assert tab.open_page("https://example.com")[1]["title"] == "Title"


@pytest.mark.parametrize(
    ("url", "reason"),
    [("chrome-error://chromewebdata/", "ended on a browser error page"), ("about:blank", "stayed blank")],
)
def test_a_blank_page_is_given_its_own_reason(fake: FakeRelay, monkeypatch, url, reason):
    monkeypatch.setattr(tab, "LOAD_SECONDS", 0.2)
    fake.evaluated = {"result": {"value": [url, "", "", "complete"]}}
    with pytest.raises(tab.PageError, match=reason) as caught:
        tab.open_page("https://example.com")
    assert "dialog" not in str(caught.value) and fake.closed == ["T1"]


@pytest.mark.skipif(shutil.which("node") is None, reason="読み取りの式の実行にNode.jsを使う")
def test_the_read_expression_is_not_shadowed_by_named_elements():
    # name="title" などの要素は、documentの同名のプロパティを隠す（実物のHTMLの仕様）。
    script = (
        "class Document { get title() { return 'Title' } get body() { return {innerText: 'Body text'} }"
        " get readyState() { return 'complete' } }\n"
        "const document = Object.create(Document.prototype);\n"
        "for (const name of ['title', 'body', 'readyState']) Object.defineProperty(document, name, {value: {}});\n"
        "const location = {href: 'https://example.com/'};\n"
        f"console.log(JSON.stringify({tab._READ}))"
    )
    done = subprocess.run([shutil.which("node"), "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(done.stdout) == ["https://example.com/", "Title", "Body text", "complete"]


def test_probe_and_stop_the_relay(fake: FakeRelay):
    assert relay.running()
    assert relay.stop()
    assert fake.paths == ["_probe/close", "_probe/shutdown"]
    assert not relay.state_file().parent.exists() and not relay.running()


@pytest.mark.parametrize("upgrades", [False, True])
def test_a_port_that_never_answers_is_given_up_quickly(tmp_path: Path, monkeypatch, upgrades):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path / "data"))
    release = threading.Event()

    def refuse(command, window):
        raise RuntimeError("not started in this test")

    monkeypatch.setattr(relay, "kitetab", lambda: "kitetab")
    monkeypatch.setattr(relay.platforms.current(), "launch_detached", refuse)
    with socket.create_server(("127.0.0.1", 0)) as silent, serve(lambda c: release.wait(20), "127.0.0.1", 0) as stalled:
        threading.Thread(target=stalled.serve_forever, daemon=True).start()
        port = (stalled.socket if upgrades else silent).getsockname()[1]
        relay.state_file().parent.mkdir(parents=True)
        state = {"url": f"ws://127.0.0.1:{port}/devtools/browser", "token": TOKEN}
        relay.state_file().write_text(json.dumps(state), encoding="utf-8")
        started = time.monotonic()
        with pytest.raises(relay.BrowserSetupError, match="not started in this test"):
            relay.ensure(tmp_path)
        assert time.monotonic() - started < 5
        release.set()
        stalled.shutdown()


def test_uninstall_from_the_cli_removes_our_files_only(fake: FakeRelay, tmp_path: Path, monkeypatch, capsys):
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    # Windowsの登録解除はレジストリに触るので、ここでは呼ばれたことだけ確かめる。
    unregistered = []
    monkeypatch.setattr(cli, "uninstall_native_host", lambda: unregistered.append(True))
    monkeypatch.setattr(cli.platforms.current(), "prepare_process", lambda: None)
    data = tmp_path / "data"
    (data / "settings.json").write_text("{}", encoding="utf-8")
    (data / "chrome-profile").mkdir()
    foreign = tmp_path / ".grok" / "skills" / "kiterecall" / "SKILL.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_bytes("自作のスキル".encode("cp932"))
    cli.harnesses.install(["claude"])
    monkeypatch.setattr(sys, "argv", ["kiterecall", "uninstall"])
    ipc = None
    if sys.platform != "win32":
        from kiterecall.platforms import posix

        ipc = posix.socket_path(data).parent
        ipc.mkdir(mode=0o700, exist_ok=True)
    cli.main()
    assert ipc is None or not ipc.exists()
    report = json.loads(capsys.readouterr().out)
    assert report["relay_stopped"] and unregistered == [True]
    assert report["removed_skills"] == [str(tmp_path / ".claude" / "skills" / "kiterecall" / "SKILL.md")]
    assert not (data / "settings.json").exists() and (data / "chrome-profile").is_dir() and foreign.is_file()
