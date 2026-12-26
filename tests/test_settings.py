import os
from pathlib import Path

import pytest

from kiterecall import settings, typesafe


def test_only_typesafe_settings_are_read_and_old_browser_env_is_ignored(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path / "home"))
    for name in ("TYPESAFE_API_KEY", "TEXT_MODEL", "BU_CDP_URL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(FileNotFoundError, match="kiterecall install"):
        settings.load_environment()
    typesafe_env = tmp_path / "typesafe.env"
    typesafe_env.write_text("export TYPESAFE_API_KEY='test'\nTEXT_MODEL=m\nBU_CDP_URL=x\n", encoding="utf-8")
    settings.save_env_path(typesafe_env)
    settings.load_environment()
    assert os.environ["TYPESAFE_API_KEY"] == "test"
    assert "TEXT_MODEL" not in os.environ and "BU_CDP_URL" not in os.environ


def test_key_is_not_echoed_in_errors(monkeypatch):
    monkeypatch.delenv("TYPESAFE_ANSWER_COMMAND", raising=False)
    monkeypatch.setenv("TYPESAFE_API_KEY", "secret-key\r")

    def post(*args, **kwargs):
        raise typesafe.httpx.LocalProtocolError("Illegal header value b'Bearer secret-key\\r'")

    monkeypatch.setattr(typesafe.httpx, "post", post)
    with pytest.raises(typesafe.TypeSafeError) as caught:
        typesafe._evaluate({}, {})
    assert "secret-key" not in str(caught.value)
