import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from kiterecall import paths, phonebook
from kiterecall.phonebook import ProjectHomeError, phonebook_path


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


def test_phonebook_is_scoped_to_git_project(tmp_path: Path, monkeypatch):
    first = tmp_path / "first"
    second = tmp_path / "second"
    for project in (first, second):
        project.mkdir()
        subprocess.run(["git", "init", "-q", str(project)], check=True)

    nested = first / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)
    phonebook.remember("口座を見る", "https://example.com/accounts", "口座", None)
    saved = first / "kiterecall" / "bookmarks.json"
    assert phonebook_path() == saved
    assert saved.is_file()
    assert phonebook.read()[0]["url"] == "https://example.com/accounts"
    subprocess.run(["git", "-C", str(first), "check-ignore", "-q", str(saved)], check=True)

    monkeypatch.chdir(second)
    assert phonebook.read() == []
    assert phonebook_path() == second / "kiterecall" / "bookmarks.json"


def test_old_phonebook_folder_is_moved_on_first_access(tmp_path: Path, monkeypatch):
    (tmp_path / ".git").mkdir()
    old = tmp_path / "jev-bookmark"
    phonebook.remember("口座", "https://example.com/", "口座", old / "bookmarks.json")
    monkeypatch.chdir(tmp_path)
    assert phonebook.read()[0]["goal"] == "口座"
    assert not old.exists() and (tmp_path / "kiterecall" / "bookmarks.json").is_file()


def test_phonebook_requires_project_home(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ProjectHomeError, match="inside a Git project"):
        phonebook.read()
