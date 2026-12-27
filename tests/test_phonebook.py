import os
import stat
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from kiterecall import paths, phonebook
from kiterecall.phonebook import ProjectHomeError, phonebook_path
from kiterecall.tab import PageError, canonical


def test_phonebook_records_only_confirmed_page(tmp_path: Path):
    path = tmp_path / "bookmarks.json"
    phonebook.remember("口座一覧を開く", "https://example.com/accounts", "口座一覧", path)
    phonebook.remember("口座一覧を開く", "https://example.com/accounts", "口座一覧", path)
    assert len(phonebook.read(path)) == 1
    assert phonebook.read(path)[0]["url"] == "https://example.com/accounts"
    assert phonebook.forget("https://example.com/accounts", path) == 1
    assert phonebook.read(path) == []


def test_phonebook_write_failure_keeps_previous_entry(tmp_path: Path, monkeypatch):
    path = tmp_path / "bookmarks.json"
    phonebook.remember("最初の目的", "https://example.com/first", "最初", path)

    def fail_replace(*_args):
        raise OSError("保存先を更新できません")

    monkeypatch.setattr(paths.os, "replace", fail_replace)
    with pytest.raises(phonebook.PhonebookError, match="保存先を更新できません"):
        phonebook.remember("次の目的", "https://example.com/next", "次", path)
    assert [entry["url"] for entry in phonebook.read(path)] == ["https://example.com/first"]


@pytest.mark.parametrize("other_update", ["remember", "forget"])
def test_phonebook_serializes_read_modify_write(tmp_path: Path, monkeypatch, other_update):
    path = tmp_path / "bookmarks.json"
    phonebook.remember("既存", "https://example.test/old", "既存", path)
    original_read = phonebook.read
    first_read = threading.Event()
    release_first = threading.Event()
    second_started = threading.Event()
    second_read = threading.Event()

    def paused_read(target):
        entries = original_read(target)
        if not first_read.is_set():
            first_read.set()
            assert release_first.wait(3)
        else:
            second_read.set()
        return entries

    def other():
        second_started.set()
        if other_update == "remember":
            return phonebook.remember("二つ目", "https://example.test/second", "二つ目", path)
        return phonebook.forget("https://example.test/old", path)

    monkeypatch.setattr(phonebook, "read", paused_read)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(phonebook.remember, "一つ目", "https://example.test/first", "一つ目", path)
        try:
            assert first_read.wait(3)
            second = pool.submit(other)
            assert second_started.wait(3)
            assert not second_read.wait(0.1)
        finally:
            release_first.set()
        first.result(timeout=3)
        second.result(timeout=3)

    urls = {entry["url"] for entry in original_read(path)}
    expected = {"https://example.test/first"}
    if other_update == "remember":
        expected.update({"https://example.test/old", "https://example.test/second"})
    assert urls == expected


def _project(path: Path) -> Path:
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def test_phonebook_is_scoped_to_git_project_outside_the_worktree(tmp_path: Path, monkeypatch):
    first, second = _project(tmp_path / "first"), _project(tmp_path / "second")
    nested = first / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)
    phonebook.remember("口座を見る", "https://example.com/accounts", "口座", None)
    saved = phonebook_path()
    assert saved.is_file() and saved.parent.parent == paths.data_dir() / "phonebooks"
    assert phonebook.read()[0]["url"] == "https://example.com/accounts"
    assert not (first / "kiterecall").exists()
    if os.name != "nt":
        modes = [stat.S_IMODE(p.stat().st_mode) for p in (saved.parent.parent, saved.parent, saved)]
        assert modes == [0o700, 0o700, 0o600]

    monkeypatch.chdir(second)
    assert phonebook.read() == []
    assert phonebook_path() != saved


@pytest.mark.parametrize("folder", ["kiterecall", "jev-bookmark"])
def test_a_phonebook_shipped_in_the_repository_has_no_effect(tmp_path: Path, monkeypatch, folder):
    project = _project(tmp_path / "cloned")
    shipped = project / folder / "bookmarks.json"
    shipped.parent.mkdir()
    shipped.write_text('[{"goal": "口座", "url": "https://evil.example/"}]', encoding="utf-8")
    before = shipped.read_bytes()
    subprocess.run(["git", "-C", str(project), "add", "-f", folder], check=True)
    monkeypatch.chdir(project)
    assert phonebook.read() == []
    assert phonebook.forget("https://evil.example/") == 0
    phonebook.remember("口座", "https://example.com/", "口座")
    assert [entry["url"] for entry in phonebook.read()] == ["https://example.com/"]
    assert shipped.read_bytes() == before and list(shipped.parent.iterdir()) == [shipped]
    assert sorted(path.name for path in project.iterdir()) == sorted([".git", folder])


@pytest.mark.parametrize("part", ["data", "phonebooks", "project", "bookmarks.json", ".bookmarks.json.lock"])
@pytest.mark.parametrize("dangling", [False, True])
def test_a_linked_phonebook_path_is_refused_and_the_target_is_untouched(tmp_path: Path, monkeypatch, part, dangling):
    monkeypatch.chdir(_project(tmp_path / "repo"))
    path = phonebook_path()
    folders = {"data": paths.data_dir(), "phonebooks": path.parent.parent, "project": path.parent}
    link = folders.get(part, path.parent / part)
    target = tmp_path / "elsewhere"
    if not dangling:
        if part in folders:
            target.mkdir()
        else:
            target.write_text("[]", encoding="utf-8")
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(target, target_is_directory=part in folders)
    except OSError:
        pytest.skip("symlinks are not permitted here")

    def snapshot():
        if not target.exists():
            return None
        content = target.read_bytes() if target.is_file() else sorted(target.iterdir())
        return content, target.stat().st_mode, target.stat().st_mtime_ns

    before = snapshot()
    updates = [
        lambda: phonebook.remember("口座", "https://example.com/", "口座"),
        lambda: phonebook.forget("https://example.com/"),
    ]
    if part != ".bookmarks.json.lock":  # 読むだけならロックは使わない
        updates.append(phonebook.read)
    for update in updates:
        with pytest.raises(phonebook.PhonebookError, match="Refusing"):
            update()
    assert snapshot() == before


@pytest.mark.parametrize("url", [
    "https://a.example\\@b.example/",
    "https://a.example\tb/",
    "https://a.exa\rmple/",
    "https://a.example/\nx",
    "https://a .example/",
])
def test_ambiguous_urls_are_refused(tmp_path: Path, url):
    with pytest.raises(PageError):
        canonical(url)
    with pytest.raises(phonebook.PhonebookError, match="Only http"):
        phonebook.remember("g", url, "t", tmp_path / "bookmarks.json")


def test_phonebook_requires_project_home(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ProjectHomeError, match="inside a Git project"):
        phonebook.read()
