import os
from pathlib import Path

import pytest

from kiterecall import platforms, settings, typesafe


def test_only_typesafe_settings_are_read_and_old_browser_env_is_ignored(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path / "home"))
    for name in ("TYPESAFE_API_KEY", "TEXT_MODEL", "BU_CDP_URL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(platforms.BrowserSetupError, match="kiterecall install"):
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


@pytest.mark.parametrize(
    "value",
    [
        '"/p/my judge.py" --mode x', "'/p/my judge.py' --mode 'x y'", "sh -c 'cat -'", '"a" "b"',
        '"python3 -c \\"print(1)\\""',
    ],
)
def test_quotes_inside_a_command_are_kept(tmp_path: Path, value: str):
    env_file = tmp_path / "typesafe.env"
    env_file.write_text(f"TYPESAFE_ANSWER_COMMAND={value}\n", encoding="utf-8")
    assert settings.check_env_file(env_file)["TYPESAFE_ANSWER_COMMAND"] == value


@pytest.mark.parametrize("filler", ["a" * 300, "判" * 100])
def test_a_quoted_command_longer_than_a_file_name_is_read(tmp_path: Path, filler: str):
    env_file = tmp_path / "typesafe.env"
    env_file.write_text(f'TYPESAFE_ANSWER_COMMAND="judge {filler}"\n', encoding="utf-8")
    assert settings.check_env_file(env_file)["TYPESAFE_ANSWER_COMMAND"] == f"judge {filler}"


@pytest.mark.parametrize(("value", "read"), [('"k"', "k"), ("'k'", "k"), ('"sh -c \'cat -\'"', "sh -c 'cat -'")])
def test_one_enclosing_quote_pair_and_bom_are_removed(tmp_path: Path, value: str, read: str):
    env_file = tmp_path / "typesafe.env"
    env_file.write_text(f"TYPESAFE_API_KEY={value}\n", encoding="utf-8-sig")
    assert settings.check_env_file(env_file) == {"TYPESAFE_API_KEY": read}


@pytest.mark.parametrize("quote", ['"', "'"])
def test_a_quoted_program_path_with_spaces_keeps_its_quotes(tmp_path: Path, quote: str):
    program = tmp_path / "my judge.py"
    program.write_text("", encoding="utf-8")
    env_file = tmp_path / "typesafe.env"
    env_file.write_text(f"TYPESAFE_ANSWER_COMMAND={quote}{program}{quote}\n", encoding="utf-8")
    assert settings.check_env_file(env_file)["TYPESAFE_ANSWER_COMMAND"] == f"{quote}{program}{quote}"


@pytest.mark.skipif(os.name == "nt", reason="ファイルの権限はmacOSとLinuxで確かめる")
def test_install_makes_the_env_file_private(tmp_path: Path):
    env_file = tmp_path / "typesafe.env"
    env_file.write_text("TYPESAFE_API_KEY=x\n", encoding="utf-8")
    env_file.chmod(0o644)
    link = tmp_path / "link.env"
    link.symlink_to(env_file)
    settings.save_env_path(link)
    assert env_file.stat().st_mode & 0o777 == 0o600
