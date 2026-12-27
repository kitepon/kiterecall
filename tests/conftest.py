import tempfile

import pytest


@pytest.fixture(autouse=True)
def _isolated_machine(tmp_path_factory, monkeypatch):
    """利用者の中継の接続先、Chromeの履歴、KiteRecallの設定に、試験を触れさせない。"""
    machine = tmp_path_factory.mktemp("machine")
    # 古い写しの掃除が、開発者の本物の一時フォルダーに届かないようにする。
    (machine / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(machine / "tmp"))
    monkeypatch.setenv("KITETAB_STATE_FILE", str(machine / "kitetab" / "endpoint"))
    monkeypatch.setenv("KITETAB_CHROME_DIR", str(machine / "chrome"))
    monkeypatch.setenv("KITERECALL_HOME", str(machine / "data"))
    monkeypatch.delenv("KITERECALL_CHROME_PROFILE", raising=False)
