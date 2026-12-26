from pathlib import Path

import pytest

from kiterecall import harnesses


def test_every_harness_adapter_fills_the_same_contract():
    assert set(harnesses.ALL) == {"claude", "codex", "cursor", "grok"}
    for harness in harnesses.ALL.values():
        assert harness.NOTES.startswith("## ")
        assert callable(harness.detect) and callable(harness.skill_dir)


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return tmp_path


def test_skill_install_is_repeatable_and_per_harness(home: Path):
    first = harnesses.install(list(harnesses.ALL))
    assert [item["changed"] for item in first] == [True] * 4
    assert [item["changed"] for item in harnesses.install(list(harnesses.ALL))] == [False] * 4
    claude = (home / ".claude" / "skills" / "kiterecall" / "SKILL.md").read_text(encoding="utf-8")
    codex = (home / ".codex" / "skills" / "kiterecall" / "SKILL.md").read_text(encoding="utf-8")
    assert claude.startswith("---\nname: kiterecall\n")
    assert "## Running in Claude Code" in claude and "## Running in Codex" not in claude
    assert "## Running in Codex" in codex and "{harness_notes}" not in codex
    assert all(entry["installed"] and entry["current"] for entry in harnesses.status().values())


def test_skill_install_keeps_a_foreign_skill(home: Path):
    foreign = home / ".grok" / "skills" / "kiterecall" / "SKILL.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("自作のスキル\n", encoding="utf-8")
    with pytest.raises(harnesses.HarnessError, match="another kiterecall skill"):
        harnesses.install(["grok"])
    assert foreign.read_text(encoding="utf-8") == "自作のスキル\n"
    with pytest.raises(harnesses.HarnessError, match="Unsupported harness"):
        harnesses.install(["vim"])


def test_uninstall_and_reinstall_remove_only_our_skills(home: Path):
    old = home / ".claude" / "skills" / "jev-bookmarks" / "SKILL.md"
    old.parent.mkdir(parents=True)
    old.write_text("<!-- jev-bookmarks:managed -->\n", encoding="utf-8")
    foreign = home / ".grok" / "skills" / "kiterecall" / "SKILL.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("自作のスキル\n", encoding="utf-8")
    harnesses.install(["claude"])
    assert not old.parent.exists()
    assert harnesses.uninstall() == [str(home / ".claude" / "skills" / "kiterecall" / "SKILL.md")]
    assert harnesses.uninstall() == [] and foreign.is_file()
