"""普段使うChromeの閲覧履歴。``History`` を本人だけの一時フォルダーへ写し、写しだけを読む。"""

import json
import math
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
import unicodedata
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

from . import platforms
from .paths import chrome_user_data_dir

PROFILE_ENV = "KITERECALL_CHROME_PROFILE"
CANDIDATE_LIMIT = 80
_SNAPSHOT_PREFIX = "kiterecall-history-"
_STALE_SECONDS = 600  # これより新しい写しは、実行中の別の読み取りのものかもしれない
_QUERY = (
    "SELECT url, title, last_visit_time, visit_count FROM urls"
    " WHERE hidden = 0 AND (url LIKE 'http://%' OR url LIKE 'https://%')"
    " ORDER BY last_visit_time DESC LIMIT 50000"
)
_WORDS = re.compile(r"[a-z0-9]{2,}")
_KATAKANA = re.compile(r"[\u30a0-\u30ff\uff70\u30fc]{2,}")
_KANJI = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]{2,}")
# ハングルなど、上のどれでもない文字の並び。ひらがなは助詞が多いので使わない。
_OTHER = re.compile(r"[^\W\d_a-z\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]{2,}")


class HistoryError(RuntimeError):
    pass


def _mode(path: Path) -> int:
    """リンクをたどった先の種類。無ければ0。読めない時は ``OSError``（黙って「履歴なし」にしない）。"""
    try:
        return os.stat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return 0


def _user_data_dir() -> Path:
    try:
        directory = chrome_user_data_dir()
    except platforms.BrowserSetupError as exc:
        raise HistoryError(str(exc)) from exc
    if not stat.S_ISDIR(_mode(directory)):
        raise HistoryError(
            f"The Chrome user data directory does not exist: {directory}. "
            "Set KITETAB_CHROME_DIR to the directory of the Chrome you use"
        )
    return directory


def _valid_profile(name: object) -> bool:
    return (
        isinstance(name, str)
        and 1 <= len(name) <= 128
        and name not in {".", "..", "System Profile", "Guest Profile"}
        and not any(character in name for character in "/\\:\0")
        and Path(name).name == name
    )


def _has_history(directory: Path, name: object) -> bool:
    return _valid_profile(name) and stat.S_ISREG(_mode(directory / name / "History"))


def _local_state(directory: Path) -> dict:
    try:
        data = json.loads((directory / "Local State").read_text(encoding="utf-8", errors="replace"))
    except (FileNotFoundError, ValueError):
        return {}
    profile = data.get("profile") if isinstance(data, dict) else None
    return profile if isinstance(profile, dict) else {}


def _select_profile(directory: Path) -> str | None:
    """使うプロファイルを一つ選ぶ。履歴がまだ無ければ None。"""
    chosen = os.environ.get(PROFILE_ENV)
    if chosen is not None:
        if not _has_history(directory, chosen):
            raise HistoryError(f"{PROFILE_ENV}={chosen!r} is not a profile with a History file in {directory}")
        return chosen
    state = _local_state(directory)
    active, cache = state.get("last_active_profiles"), state.get("info_cache")
    names = [
        state.get("last_used"),
        *(active if isinstance(active, list) else []),
        "Default",
        *(cache if isinstance(cache, dict) else []),
        *sorted(path.name for path in directory.glob("Profile *")),
    ]
    return next((name for name in names if _has_history(directory, name)), None)


def _copy(source: Path, target: Path) -> None:
    if not stat.S_ISREG(os.lstat(source).st_mode):
        raise HistoryError(f"{source} is not a regular file")
    platforms.current().copy_sqlite_file(source, target)


def _snapshot(profile: Path) -> list[tuple]:
    with tempfile.TemporaryDirectory(prefix=_SNAPSHOT_PREFIX) as folder:
        copy = Path(folder) / "History"
        _copy(profile / "History", copy)
        # -shm は写さない。SQLite が写しの -wal から作り直す。
        for suffix in ("-wal", "-journal"):
            if os.path.lexists(profile / f"History{suffix}"):
                _copy(profile / f"History{suffix}", Path(f"{copy}{suffix}"))
        # 読み取り専用では開かない。書きかけのジャーナルを、写しの上で巻き戻せるようにする。
        connection = sqlite3.connect(copy, timeout=2.0)
        try:
            connection.execute("PRAGMA trusted_schema = OFF")
            connection.text_factory = lambda raw: raw.decode("utf-8", "replace")
            connection.execute("PRAGMA query_only = ON")
            return connection.execute(_QUERY).fetchall()
        finally:
            connection.close()


def _sweep_stale_snapshots() -> None:
    """強制終了で残った履歴の写しを消す。消せなくても、履歴の読み取りは止めない。"""
    now = time.time()
    with suppress(OSError), os.scandir(tempfile.gettempdir()) as entries:
        for entry in entries:
            if not entry.name.startswith(_SNAPSHOT_PREFIX):
                continue
            with suppress(OSError):
                info = entry.stat(follow_symlinks=False)
                # 一時フォルダーは他人と共有のことがある。自分の本物のフォルダーだけを消す。
                if (
                    stat.S_ISDIR(info.st_mode)
                    and not entry.is_junction()
                    and (not hasattr(os, "getuid") or info.st_uid == os.getuid())
                    and now - info.st_mtime >= _STALE_SECONDS
                ):
                    shutil.rmtree(entry.path, ignore_errors=True)


def _rows(directory: Path, name: str) -> list[tuple]:
    _sweep_stale_snapshots()
    profile = directory / name
    for attempt in (0, 1):
        try:
            if not stat.S_ISDIR(os.lstat(profile).st_mode):
                raise HistoryError(f"{profile} is not a directory")
            return _snapshot(profile)
        except (sqlite3.DatabaseError, OSError) as exc:
            # 使用中のChromeが書いている最中の写しは、壊れて見えたり、ジャーナルが消えたりする。
            transient = isinstance(exc, (sqlite3.DatabaseError, FileNotFoundError)) or (
                getattr(exc, "winerror", None) in (32, 33)  # Windowsの共有違反とロック違反
            )
            if attempt or not transient:
                hint = (
                    ". On macOS, allow the app that runs kiterecall in System Settings > Privacy & Security"
                    if isinstance(exc, PermissionError)
                    else ""
                )
                raise HistoryError(f"Cannot read the Chrome history of {profile}: {exc}{hint}") from exc
            time.sleep(0.05)


def _terms(goal: str) -> set[str]:
    text = unicodedata.normalize("NFKC", goal).casefold()
    words = {word for pattern in (_WORDS, _KATAKANA, _KANJI, _OTHER) for word in pattern.findall(text)}
    for run in _KANJI.findall(text):
        if 3 <= len(run) <= 8:  # 複合語は2字ずつでも当てる
            words.update(run[index : index + 2] for index in range(len(run) - 1))
    return words


def _rank(goal: str, rows: list[tuple], now: float) -> list[dict]:
    words = _terms(goal)
    pages: dict[tuple, tuple] = {}
    for url, title, visited, count in rows:  # 新しい順なので、同じページは最初の1件が最新
        if not isinstance(url, str) or not url or len(url) > 8192:
            continue
        try:
            parts = urlsplit(url)
            scheme, host, port = parts.scheme, parts.hostname, parts.port
        except ValueError:
            continue
        if scheme not in ("http", "https") or not host:
            continue
        path = parts.path or "/"
        authority = f"{host}:{port}" if port and port != {"http": 80, "https": 443}[scheme] else host
        title = title[:500] if isinstance(title, str) else ""
        visited = visited if isinstance(visited, int) and visited > 0 else 0
        count = count if isinstance(count, int) and count > 0 else 0
        pages.setdefault((scheme, authority, path), (url, title, visited, count, f"{title} {host} {path}"))
    ranked = []
    for url, title, visited, count, text in pages.values():
        # WebKitの時刻（1601年からのマイクロ秒）をUNIX時刻のミリ秒にする。
        unix_ms = max(0.0, (visited / 1_000_000 - 11_644_473_600) * 1000.0) if visited else 0.0
        text = unicodedata.normalize("NFKC", text).casefold()
        matches = sum(word in text for word in words)
        age_days = max(0.0, (now * 1000 - unix_ms) / 86_400_000)
        score = matches * 20 + math.log1p(count) * 2 + 4 / (1 + age_days / 30)
        ranked.append((score, visited, {"url": url, "title": title, "visitCount": count, "lastVisitTime": unix_ms}))
    ranked.sort(key=lambda entry: entry[:2], reverse=True)
    return [item for _, _, item in ranked[:CANDIDATE_LIMIT]]


def search(goal: str) -> list[dict]:
    """目的に近い順の候補を最大80件返す。履歴がまだ無ければ空、読めなければ ``HistoryError``。"""
    try:
        directory = _user_data_dir()
        name = _select_profile(directory)
    except OSError as exc:
        raise HistoryError(f"Cannot read the Chrome user data directory: {exc}") from exc
    return _rank(goal, _rows(directory, name), time.time()) if name else []


def status() -> dict:
    directory = chrome_user_data_dir()
    profile, readable = None, False
    try:
        profile = _select_profile(_user_data_dir())
        if profile:
            _rows(directory, profile)
            readable = True
    except (HistoryError, OSError):
        pass
    return {
        "chrome_user_data_dir": str(directory),
        "profile": profile,
        "history_readable": readable,
        "remote_debugging_enabled": (directory / "DevToolsActivePort").is_file(),
    }
