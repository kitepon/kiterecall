"""中継とのやりとりを、本物の通信と本物のコードで確かめる。中継の側だけが偽物。"""

import hmac
import json
import shutil
import socket
import subprocess
import threading
import time

import pytest
from websockets.sync.server import serve

from kiterecall import relay, tab

TOKEN = "fake-token"
PROOF_KEY = "cd" * 32


def _proof(key: bytes):
    """接続の応答へ、nonce の HMAC を足す。"""
    def respond(connection, request, response):
        nonce = request.headers.get("X-KiteTab-Nonce", "")
        response.headers["X-KiteTab-Proof"] = hmac.new(key, nonce.encode("ascii"), "sha256").hexdigest()

    return respond


def _write_state(port: int, **extra) -> None:
    relay.state_file().parent.mkdir(parents=True, exist_ok=True)
    state = {"url": f"ws://127.0.0.1:{port}/devtools/browser", "token": TOKEN, "version": "0.1.3", **extra}
    relay.state_file().write_text(json.dumps(state), encoding="utf-8")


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
        self.refusal: str | None = None  # Chromeへつなげない時に中継が閉じる理由
        self.silent = False  # 利用者が許可の確認に答えていない
        self.lost: tuple[str, str | None] | None = None  # (この命令で, 中継が閉じる理由 / "error" / 返事なし)
        self.hung: set[str] = set()  # 返事をしない命令
        self.failed: set[str] = set()  # CDPのエラーを返す命令

    def handle(self, connection):
        if connection.request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return connection.close(1008)
        path = connection.request.path.removeprefix("/devtools/browser/")
        self.paths.append(path)
        if path.startswith("_probe/"):
            return connection.close(1000)
        if self.refusal:
            return connection.close(1011, self.refusal)
        if self.silent:
            return list(connection)
        held = None  # ダイアログや固まったページで、返事を止めている読取
        for raw in connection:
            message = json.loads(raw)
            session = message.get("sessionId")
            if self.lost and message["method"] == self.lost[0]:
                how = self.lost[1]
                if how == "error":
                    connection.send(json.dumps({"id": message["id"], "error": {"message": "upstream closed"}}))
                elif how:
                    return connection.close(1011, how)
                continue
            if message["method"] in self.hung:
                continue
            if message["method"] in self.failed:
                connection.send(json.dumps({"id": message["id"], "error": {"message": "No target with given id"}}))
                continue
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
def fake(monkeypatch):
    monkeypatch.delenv("KITETAB_SCOPE", raising=False)
    relay_double = FakeRelay()
    prove = _proof(bytes.fromhex(PROOF_KEY))
    with serve(relay_double.handle, "127.0.0.1", 0, process_response=prove) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _write_state(server.socket.getsockname()[1], proofKey=PROOF_KEY)
        yield relay_double
        server.shutdown()


def test_open_and_find_a_tab_through_the_relay(fake: FakeRelay):
    target, page = tab.open_page("https://Example.com")
    assert fake.tabs[target] == "https://example.com/"
    assert page == {"url": "https://example.com/", "title": "Title", "text": "Body text"}
    assert tab.find_page("https://example.com") == page
    with pytest.raises(tab.PageError, match="No tab shows.*open the page again with KiteRecall"):
        tab.find_page("https://example.com/other")
    assert set(fake.paths) == {"ab-kiterecall"}


# 理由の文字列は kitetab の relay.mjs が閉じる時に送るもの。
@pytest.mark.parametrize(
    ("refusal", "said"),
    [
        ("upstream error: connect ECONNREFUSED 127.0.0.1:9222", "is not running"),
        ("ENOENT DevToolsActivePort: open Chrome, go to chrome://inspect/#remote-debugging and turn remote", "is off"),
        ("upstream error: Unexpected server response: 403", '"Allow remote debugging?"'),
        ("upstream closed", '"Allow remote debugging?"'),
        (None, "Google Chrome did not answer."),  # 答えないまま時間切れ
        ("EPERM reading DevToolsActivePort: allow this node to access Chrome's data (macOS privacy sett", "Privacy &"),
        ("EACCES reading DevToolsActivePort: allow this node to access Chrome's data (macOS privacy set", "(EACCES)"),
        (
            "upstream error: write EPIPE",
            "Cannot connect to Google Chrome (write EPIPE). Check that Google Chrome is open and run the command"
            " again.",
        ),
        ("Chrome restarted", "Cannot connect to Google Chrome (Chrome restarted)."),
    ],
)
@pytest.mark.parametrize("use", [tab.open_page, tab.find_page])
def test_a_chrome_that_cannot_be_reached_says_what_to_do(fake: FakeRelay, monkeypatch, use, refusal, said):
    fake.refusal, fake.silent = refusal, refusal is None
    monkeypatch.setattr(tab._Cdp.__call__, "__defaults__", (None, None, 0.2))
    with pytest.raises(tab.PageError) as caught:
        use("https://example.com")
    message = str(caught.value)
    assert said in message
    assert "1011" not in message and "upstream" not in message


@pytest.mark.parametrize("use", [tab.open_page, tab.find_page])
def test_silence_before_any_reply_names_the_prompt_and_a_restart(fake: FakeRelay, monkeypatch, use):
    fake.silent = True
    monkeypatch.setattr(tab._Cdp.__call__, "__defaults__", (None, None, 0.2))
    with pytest.raises(tab.PageError) as caught:
        use("https://example.com")
    message = str(caught.value)
    assert message.startswith("Google Chrome did not answer.")
    assert '"Allow remote debugging?"' in message and "restart it" in message
    assert "30 s" not in message and "did not allow" not in message


def _found(fake: FakeRelay, monkeypatch) -> str:
    """答えないタブやChromeに対する find_page の失敗の文。"""
    fake.tabs["T1"] = "https://example.com/"
    monkeypatch.setattr(tab._Cdp.__call__, "__defaults__", (None, None, 0.2))
    monkeypatch.setattr(tab._read, "__defaults__", (1,))
    with pytest.raises(tab.PageError) as caught:
        tab.find_page("https://example.com")
    return str(caught.value)


def test_a_page_that_does_not_answer_the_read_names_the_stuck_script(fake: FakeRelay, monkeypatch):
    fake.hung = {"Runtime.evaluate"}
    message = _found(fake, monkeypatch)
    assert message.startswith("Cannot read the page: it did not answer within 1 s")
    assert "stuck" in message and "dialog" in message
    assert "close its tab" in message and "open the page again with KiteRecall" in message
    assert fake.detached == ["T1"]


@pytest.mark.parametrize("failed", [{"Runtime.evaluate"}, {"Runtime.evaluate", "Target.detachFromTarget"}])
def test_an_error_answer_to_the_read_says_it_may_still_be_loading(fake: FakeRelay, monkeypatch, failed):
    fake.failed = failed
    message = _found(fake, monkeypatch)
    assert message.startswith("Cannot read the page. It may still be loading")
    assert "cannot save this page" in message
    assert "stuck" not in message and "30 s" not in message and "Target." not in message


def test_a_refused_detach_keeps_the_page(fake: FakeRelay):
    fake.tabs["T1"] = "https://example.com/"
    fake.failed = {"Target.detachFromTarget"}
    assert tab.find_page("https://example.com")["title"] == "Title"


def test_a_chrome_frozen_at_the_read_and_the_detach_is_a_lost_connection(fake: FakeRelay, monkeypatch):
    fake.hung = {"Runtime.evaluate", "Target.detachFromTarget"}
    assert _found(fake, monkeypatch).startswith("Lost the connection to Google Chrome")


def test_a_refused_command_says_to_run_again(fake: FakeRelay, monkeypatch):
    fake.failed = {"Target.attachToTarget"}
    message = _found(fake, monkeypatch)
    assert message.startswith("The operation in Chrome failed (Target.attachToTarget: No target with given id).")
    assert "For keep, the tab must still be open" in message


@pytest.mark.parametrize("use", [tab.open_page, tab.find_page])
@pytest.mark.parametrize(
    ("method", "how"),
    [
        ("Target.attachToTarget", "upstream closed"),
        ("Target.attachToTarget", "upstream error: read ECONNRESET"),
        ("Target.attachToTarget", None),
        ("Target.attachToTarget", "error"),
        ("Runtime.evaluate", "error"),  # 接続は閉じないまま、読取への返事だけが来る
    ],
)
def test_a_chrome_lost_after_it_answered_is_not_the_allow_prompt(fake: FakeRelay, monkeypatch, use, method, how):
    fake.tabs["T1"] = "https://example.com/"
    fake.lost = (method, how)
    monkeypatch.setattr(tab._Cdp.__call__, "__defaults__", (None, None, 0.2))
    with pytest.raises(tab.PageError) as caught:
        use("https://example.com")
    message = str(caught.value)
    assert message.startswith("Lost the connection to Google Chrome")
    assert "Allow" not in message and "1011" not in message and "upstream" not in message


@pytest.mark.parametrize(
    ("use", "method"), [(tab.open_page, "Target.createTarget"), (tab.find_page, "Target.getTargets")]
)
def test_an_upstream_closed_first_answer_is_the_allow_prompt(fake: FakeRelay, use, method):
    fake.lost = (method, "error")
    with pytest.raises(tab.PageError, match='"Allow remote debugging\\?"'):
        use("https://example.com")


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
    with pytest.raises(tab.PageError, match="Cannot read the page. It may still be loading"):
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


def test_the_probe_reaches_the_relay_that_proves_itself(fake: FakeRelay):
    assert relay.running()
    assert fake.paths == ["_probe/close"]


def test_every_connection_sends_a_new_nonce():
    nonces = []
    prove = _proof(bytes.fromhex(PROOF_KEY))

    def record(connection, request, response):
        nonces.append(request.headers["X-KiteTab-Nonce"])
        prove(connection, request, response)

    with serve(FakeRelay().handle, "127.0.0.1", 0, process_response=record) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _write_state(server.socket.getsockname()[1], proofKey=PROOF_KEY)
        assert relay.running() and relay.running()
        server.shutdown()
    assert len(set(nonces)) == 2


def _close(connection):
    connection.close(1000)


def _send_a_frame(connection):
    connection.send(json.dumps({"id": 1, "result": {}}))
    time.sleep(1)


def _proof_twice(connection, request, response):
    # Headers への代入は追加になる。正しい証明でも、二つあれば受け付けない。
    for _ in range(2):
        _proof(bytes.fromhex(PROOF_KEY))(connection, request, response)
    assert len(response.headers.get_all("X-KiteTab-Proof")) == 2


@pytest.mark.parametrize("handler", [_close, _send_a_frame])
@pytest.mark.parametrize(
    "prove",
    [None, _proof(TOKEN.encode()), _proof(b"wrong"), _proof_twice],
    ids=["none", "token", "wrong", "twice"],
)
def test_a_listener_without_the_proof_key_is_not_the_relay(handler, prove):
    with serve(handler, "127.0.0.1", 0, process_response=prove) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _write_state(server.socket.getsockname()[1], proofKey=PROOF_KEY)
        started = time.monotonic()
        assert not relay.running()
        with pytest.raises(tab.PageError, match="Invalid KiteTab relay proof"):
            tab.open_page("https://example.com")
        assert time.monotonic() - started < 2
        server.shutdown()


@pytest.mark.parametrize("key", [None, "", "cd" * 15, "c" * 33, "CD" * 32, 5])
def test_an_endpoint_without_a_valid_proof_key_is_never_connected(monkeypatch, key):
    _write_state(1, **({} if key is None else {"proofKey": key}))
    monkeypatch.setattr(relay, "connect", lambda *args, **kwargs: pytest.fail("connected"))
    assert relay.read_state() is None and not relay.running()


@pytest.mark.parametrize("version", [None, "0.1.2", "0.0.9", "0.1", "v0.1.3", 13])
def test_a_relay_older_than_0_1_3_is_never_connected(monkeypatch, version):
    _write_state(1, proofKey=PROOF_KEY, version=version)
    monkeypatch.setattr(relay, "connect", lambda *args, **kwargs: pytest.fail("connected"))
    assert relay.read_state() is None and not relay.running()


@pytest.mark.parametrize("version", ["0.1.3", "0.1.4-rc.1", "0.2.0", "1.0.0"])
def test_a_relay_of_0_1_3_or_newer_is_used(version):
    _write_state(1, proofKey=PROOF_KEY, version=version)
    assert relay.read_state()["version"] == version


def test_an_older_relay_is_asked_to_stop_without_a_proof():
    double = FakeRelay()
    with serve(double.handle, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _write_state(server.socket.getsockname()[1])
        relay._shutdown_unverified(relay._endpoint(relay.state_file()))
        server.shutdown()
    assert double.paths == ["_probe/shutdown"]


def test_long_titles_and_texts_are_cut_again_outside_the_page(fake: FakeRelay):
    fake.tabs["T1"] = "https://example.com/"
    fake.evaluated = {"result": {"value": ["https://example.com/", "t" * 600, "x" * 30000, "complete"]}}
    page = tab.find_page("https://example.com")
    assert (len(page["title"]), len(page["text"])) == (500, 20000)


@pytest.mark.parametrize("upgrades", [False, True])
def test_a_port_that_never_answers_is_given_up_quickly(monkeypatch, upgrades):
    release = threading.Event()

    def refuse(command):
        raise RuntimeError("not started in this test")

    monkeypatch.setattr(relay, "kitetab", lambda: "kitetab")
    monkeypatch.setattr(relay, "_installed_version", lambda executable: (0, 1, 3))
    monkeypatch.setattr(relay.platforms.current(), "launch_detached", refuse)
    with socket.create_server(("127.0.0.1", 0)) as silent, serve(lambda c: release.wait(20), "127.0.0.1", 0) as stalled:
        threading.Thread(target=stalled.serve_forever, daemon=True).start()
        _write_state((stalled.socket if upgrades else silent).getsockname()[1], proofKey=PROOF_KEY)
        started = time.monotonic()
        with pytest.raises(relay.BrowserSetupError, match="not started in this test"):
            relay.ensure()
        assert time.monotonic() - started < 5
        release.set()
        stalled.shutdown()


def test_an_extension_host_failure_does_not_ask_for_remote_debugging():
    message = tab._why_no_chrome(TimeoutError(), extension=True)
    assert "KiteTab extension" in message and "remote" not in message.lower()
