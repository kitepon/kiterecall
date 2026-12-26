"""中継とのやりとりを、本物の通信と本物のコードで確かめる。中継の側だけが偽物。"""

import json
import sys
import threading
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

    def handle(self, connection):
        if connection.request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return connection.close(1008)
        path = connection.request.path.removeprefix("/devtools/browser/")
        self.paths.append(path)
        if path.startswith("_probe/"):
            return connection.close(1000)
        for raw in connection:
            message = json.loads(raw)
            result = self.call(message["method"], message["params"], message.get("sessionId"))
            connection.send(json.dumps({"id": message["id"], "result": result}))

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
        if method == "Runtime.evaluate":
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


def test_probe_and_stop_the_relay(fake: FakeRelay):
    assert relay.running()
    assert relay.stop()
    assert fake.paths == ["_probe/close", "_probe/shutdown"]
    assert not relay.state_file().parent.exists() and not relay.running()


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
