import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from filelock import FileLock, Timeout

from .paths import write_atomic
from .tab import PageError, canonical


class PhonebookError(RuntimeError):
    pass


class ProjectHomeError(RuntimeError):
    pass


def project_home() -> Path:
    current = Path.cwd().resolve()
    for directory in (current, *current.parents):
        if (directory / ".git").exists():
            return directory
    raise ProjectHomeError("Run this inside a Git project")


def phonebook_path() -> Path:
    home = project_home()
    folder = home / "kiterecall"
    _move_legacy(home / "jev-bookmark", folder)
    return folder / "bookmarks.json"


def _move_legacy(old: Path, new: Path) -> None:
    """jev-bookmarks の電話帳フォルダーを引き継ぐ。shortcut: 二つ先の版で削除する。"""
    if new.exists() or not old.is_dir():
        return
    try:
        old.rename(new)
    except OSError as exc:
        # 別のプロセスが先に移し終えた時だけ成功とみなす。空の新しい電話帳は作らない。
        if not (new.is_dir() and not old.exists()):
            raise PhonebookError(f"Cannot move the old phonebook {old} to {new}: {exc}") from exc


@contextmanager
def _locked(path: Path):
    # 読取から置換までを一つの更新にし、同時実行による記録の消失を防ぐ。
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(path.parent, 0o700)
        with FileLock(path.with_name(f".{path.name}.lock"), timeout=10, mode=0o600, fallback_to_soft=False):
            yield
    except Timeout as exc:
        raise PhonebookError("The phonebook is busy: no lock within 10 seconds") from exc
    except OSError as exc:
        raise PhonebookError(f"Cannot update the phonebook: {exc}") from exc


def _valid_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def read(path: Path | None = None) -> list[dict]:
    path = path or phonebook_path()
    try:
        if not path.exists():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # JSON でも UTF-8 でもない内容は ValueError
        raise PhonebookError(f"Cannot read the phonebook: {exc}") from exc
    if not isinstance(data, list) or any(
        not isinstance(item, dict)
        or not isinstance(item.get("goal"), str)
        or not isinstance(item.get("url"), str)
        or not _valid_url(item["url"])
        or not isinstance(item.get("title", ""), str)
        or not isinstance(item.get("useful_at", ""), str)
        for item in data
    ):
        raise PhonebookError("The phonebook format is invalid")
    return data


def _write(path: Path, entries: list[dict]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(path.parent, 0o700)
        if path.parent.name == "kiterecall":
            ignore = path.parent / ".gitignore"
            if not ignore.exists():
                ignore.write_text("*\n!.gitignore\n", encoding="utf-8")
        write_atomic(path, (json.dumps(entries, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except OSError as exc:
        raise PhonebookError(f"Cannot write the phonebook: {exc}") from exc


def remember(goal: str, url: str, title: str, path: Path | None = None) -> dict:
    if not _valid_url(url):
        raise PhonebookError("Only http(s) page URLs can be saved")
    path = path or phonebook_path()
    entry = {
        "goal": goal,
        "url": url,
        "title": title,
        "useful_at": datetime.now(timezone.utc).isoformat(),
    }
    with _locked(path):
        entries = read(path)
        entries = [old for old in entries if not (old["goal"] == goal and old["url"] == url)]
        entries.append(entry)
        _write(path, entries)
    return entry


def _comparable(url: str) -> str:
    """``keep`` が保存する形にそろえる。URLでない指定はそのまま比べる。"""
    try:
        return canonical(url)
    except PageError:
        return url


def forget(url: str, path: Path | None = None) -> int:
    path = path or phonebook_path()
    with _locked(path):
        entries = read(path)
        kept = [item for item in entries if _comparable(item["url"]) != _comparable(url)]
        if len(kept) == len(entries):
            return 0
        _write(path, kept)
        return len(entries) - len(kept)
