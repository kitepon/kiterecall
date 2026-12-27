"""普段使うChromeの履歴の写し、順位付け、プロファイルの選び方。"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from kiterecall import history, paths

SCHEMA = (
    "CREATE TABLE urls(id INTEGER PRIMARY KEY, url TEXT, title TEXT, visit_count INTEGER,"
    " typed_count INTEGER DEFAULT 0, last_visit_time INTEGER, hidden INTEGER DEFAULT 0)"
)
INSERT = "INSERT INTO urls(url, title, visit_count, last_visit_time, hidden) VALUES (?, ?, ?, ?, ?)"


def _webkit(days_ago: float = 0) -> int:
    return int((time.time() - days_ago * 86400 + 11_644_473_600) * 1_000_000)


def _row(url: str, title: str = "", count: int = 1, days_ago: float = 0, hidden: int = 0) -> tuple:
    return url, title, count, _webkit(days_ago), hidden


def _history(profile: str = "Default", rows: tuple = ()) -> Path:
    directory = paths.chrome_user_data_dir() / profile
    directory.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(directory / "History")
    with connection:
        connection.execute(SCHEMA)
        connection.executemany(INSERT, rows)
    connection.close()
    return directory / "History"


def _urls(goal: str = "goal") -> list[str]:
    return [item["url"] for item in history.search(goal)]


def _local_state(**profile) -> None:
    (paths.chrome_user_data_dir() / "Local State").write_text(json.dumps({"profile": profile}), encoding="utf-8")


def test_goal_words_and_japanese_terms_rank_first():
    _history(rows=(
        _row("https://news.example.com/", "毎日のニュース", count=500),
        _row("https://pay.example.com/", "給与明細書の確認", days_ago=200),
        _row("https://shop.example.com/", "カート一覧", days_ago=100),
        _row("https://ci.example.com/deploy", "Staging", days_ago=300),
    ))
    assert _urls("給与明細を開きたい")[0] == "https://pay.example.com/"
    assert _urls("ｶｰﾄを見る")[0] == "https://shop.example.com/"
    assert _urls("open the STAGING deploy dashboard")[0] == "https://ci.example.com/deploy"
    assert _urls("zzz")[0] == "https://news.example.com/"
    assert history._terms("給与明細のDEPLOY 설정") >= {"給与明細", "給与", "与明", "明細", "deploy", "설정"}


def test_rows_are_filtered_deduplicated_and_bounded():
    _history(rows=(
        _row("https://Example.com/a?new=1", "t" * 600, days_ago=1),
        _row("https://example.com:443/a?old=1", "old", days_ago=9),
        _row("https://example.com:8443/a", "other port", days_ago=2),
        _row("https://example.com/hidden", hidden=1),
        _row("https://example.com/" + "x" * 8200),
        _row("file:///etc/passwd"),
        _row("http://[broken"),
        _row("https://example.com:99999/"),
        ("https://example.com/never", None, None, 0, 0),
    ))
    found = history.search("goal")
    assert sorted(item["url"] for item in found) == [
        "https://Example.com/a?new=1", "https://example.com/never", "https://example.com:8443/a",
    ]
    by_url = {item["url"]: item for item in found}
    assert len(by_url["https://Example.com/a?new=1"]["title"]) == 500
    assert abs(by_url["https://Example.com/a?new=1"]["lastVisitTime"] / 1000 - (time.time() - 86400)) < 60
    assert by_url["https://example.com/never"]["lastVisitTime"] == 0
    assert set(found[0]) == {"url", "title", "visitCount", "lastVisitTime"}


def test_at_most_80_candidates():
    _history(rows=tuple(_row(f"https://example.com/{n}") for n in range(100)))
    assert len(history.search("goal")) == 80


def test_broken_text_is_replaced_not_fatal():
    database = _history(rows=(_row("https://example.com/"),))
    connection = sqlite3.connect(database)
    with connection:
        connection.execute("UPDATE urls SET title = CAST(x'ff41' AS TEXT)")
    connection.close()
    assert history.search("goal")[0]["title"] == "\ufffdA"


def _snapshot_of_files(profile: Path) -> dict:
    return {path.name: path.read_bytes() for path in profile.iterdir()}


def test_rows_still_in_the_wal_are_read_without_touching_the_profile():
    database = _history()
    writer = sqlite3.connect(database)
    try:
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        with writer:
            writer.execute(INSERT, _row("https://example.com/wal"))
        assert Path(f"{database}-wal").stat().st_size > 0
        before = {name: data for name, data in _snapshot_of_files(database.parent).items() if name != "History-shm"}
        assert _urls() == ["https://example.com/wal"]
        after = {name: data for name, data in _snapshot_of_files(database.parent).items() if name != "History-shm"}
        assert after == before
    finally:
        writer.close()


def test_a_hot_rollback_journal_is_rolled_back_on_the_copy():
    database = _history(rows=tuple(_row(f"https://example.com/{n}", "committed") for n in range(300)))
    # cache_size=1 で、書きかけの行が本体のファイルへあふれる。巻き戻せるのは -journal だけ。
    crash = (
        "import os, sqlite3, sys\n"
        "c = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
        "c.execute('PRAGMA cache_size = 1'); c.execute('BEGIN')\n"
        "c.execute('UPDATE urls SET title = ?', ('uncommitted' + 'x' * 400,))\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", crash, str(database)], check=True)
    assert Path(f"{database}-journal").stat().st_size > 0
    assert b"uncommitted" in database.read_bytes()
    before = _snapshot_of_files(database.parent)
    assert {item["title"] for item in history.search("goal")} == {"committed"}
    assert _snapshot_of_files(database.parent) == before


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"last_used": "Profile 2"}, "two"),
        ({"last_used": "Profile 9", "last_active_profiles": ["../x", "Profile 2"]}, "two"),
        ({"last_used": "System Profile"}, "default"),
        ({}, "default"),
    ],
)
def test_one_profile_is_chosen_from_local_state(state, expected):
    _history("Default", (_row("https://example.com/default"),))
    _history("Profile 2", (_row("https://example.com/two"),))
    _history("System Profile", (_row("https://example.com/system"),))
    _local_state(**state)
    assert _urls() == [f"https://example.com/{expected}"]


@pytest.mark.parametrize("state", [{"info_cache": {"Work": {}}}, None])
def test_without_a_default_profile_another_one_is_found(state):
    name = "Work" if state else "Profile 1"
    _history(name, (_row("https://example.com/work"),))
    if state:
        _local_state(**state)
    assert _urls() == ["https://example.com/work"]


def test_the_profile_can_be_named(monkeypatch):
    _history("Default", (_row("https://example.com/default"),))
    _history("Profile 3", (_row("https://example.com/three"),))
    monkeypatch.setenv("KITERECALL_CHROME_PROFILE", "Profile 3")
    assert _urls() == ["https://example.com/three"]
    for bad in ("", "..", "a/b", "a\\b", "C:", "Guest Profile", "Profile 4", "x" * 129):
        monkeypatch.setenv("KITERECALL_CHROME_PROFILE", bad)
        with pytest.raises(history.HistoryError, match="KITERECALL_CHROME_PROFILE"):
            history.search("goal")


def test_no_history_yet_is_empty_but_a_missing_directory_is_an_error(monkeypatch):
    with pytest.raises(history.HistoryError, match="KITETAB_CHROME_DIR"):
        history.search("goal")
    paths.chrome_user_data_dir().mkdir()
    assert history.search("goal") == []
    _history()
    assert history.search("goal") == []
    monkeypatch.setenv("KITETAB_CHROME_DIR", "relative")
    with pytest.raises(history.HistoryError, match="KITETAB_CHROME_DIR"):
        history.search("goal")


def test_a_history_that_is_not_a_database_is_an_error():
    database = _history()
    database.write_bytes(b"not a database" * 100)
    with pytest.raises(history.HistoryError, match="Cannot read the Chrome history"):
        history.search("goal")
    assert history.status()["history_readable"] is False


@pytest.mark.skipif(os.name == "nt", reason="シンボリックリンクはmacOSとLinuxで確かめる")
@pytest.mark.parametrize("linked", ["History", "History-journal", "profile"])
def test_symlinks_are_not_followed(tmp_path: Path, linked):
    database = _history(rows=(_row("https://example.com/"),))
    outside = tmp_path / "outside"
    if linked == "profile":
        database.parent.rename(outside)
        database.parent.symlink_to(outside)
    elif linked == "History":
        database.rename(outside)
        database.symlink_to(outside)
    else:
        outside.write_bytes(b"")
        Path(f"{database}-journal").symlink_to(outside)
    with pytest.raises(history.HistoryError, match="not a"):
        history.search("goal")


def test_one_transient_failure_is_retried(monkeypatch):
    _history(rows=(_row("https://example.com/"),))
    real, calls = history._snapshot, []

    def flaky(profile):
        calls.append(profile)
        if len(calls) == 1:
            raise sqlite3.DatabaseError("database disk image is malformed")
        return real(profile)

    monkeypatch.setattr(history, "_snapshot", flaky)
    assert _urls() == ["https://example.com/"] and len(calls) == 2


def test_status_names_what_is_read():
    _history(rows=(_row("https://example.com/"),))
    (paths.chrome_user_data_dir() / "DevToolsActivePort").write_text("1\n/x\n", encoding="utf-8")
    assert history.status() == {
        "chrome_user_data_dir": str(paths.chrome_user_data_dir()),
        "profile": "Default",
        "history_readable": True,
        "remote_debugging_enabled": True,
    }


def _leftover(name: str = "kiterecall-history-left", age: float = 601) -> Path:
    folder = Path(tempfile.gettempdir()) / name
    folder.mkdir()
    (folder / "History").write_bytes(b"copy")
    os.utime(folder, (time.time() - age,) * 2)
    return folder


@pytest.mark.parametrize("read", [lambda: history.search("goal"), history.status])
def test_an_old_copy_left_by_a_killed_run_is_removed(read):
    _history(rows=(_row("https://example.com/"),))
    left, other = _leftover(), _leftover("someone-else")
    read()
    assert not left.exists() and other.exists()


def test_a_recent_copy_of_another_running_search_is_left_alone():
    _history(rows=(_row("https://example.com/"),))
    running = _leftover(age=590)
    history.search("goal")
    assert (running / "History").exists()


def test_a_link_named_like_a_copy_is_neither_followed_nor_removed(tmp_path: Path):
    _history(rows=(_row("https://example.com/"),))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_bytes(b"keep")
    os.utime(outside, (time.time() - 3600,) * 2)
    link = Path(tempfile.gettempdir()) / "kiterecall-history-link"
    try:
        link.symlink_to(outside, target_is_directory=True)
        os.utime(link, (time.time() - 3600,) * 2, follow_symlinks=False)
    except (OSError, NotImplementedError):
        pytest.skip("この環境では、古い日時のリンクを作れない")
    history.search("goal")
    assert link.is_symlink() and (outside / "keep").read_bytes() == b"keep"


def test_a_failed_cleanup_does_not_stop_the_search(monkeypatch):
    _history(rows=(_row("https://example.com/"),))
    left, real, refused = _leftover(), shutil.rmtree, []

    def rmtree(path, *args, **kwargs):
        if Path(path) == left:
            refused.append(path)
            raise OSError("busy")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", rmtree)
    assert _urls() == ["https://example.com/"]
    assert refused and left.exists()
