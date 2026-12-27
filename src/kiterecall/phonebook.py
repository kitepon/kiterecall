import hashlib
import json
import os
import stat
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from filelock import FileLock, Timeout

from .paths import data_dir, write_atomic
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
    """端末の ``data_dir`` にある、このプロジェクトの電話帳。作業ツリーの中は読み書きしない。"""
    home = os.path.normcase(str(project_home()))
    key = hashlib.sha256(home.encode("utf-8", "surrogatepass")).hexdigest()
    return data_dir() / "phonebooks" / key / "bookmarks.json"


def _folders(path: Path) -> list[Path]:
    """KiteRecallが持つフォルダー。上から順。"""
    root = data_dir()
    if path.parent.parent == root / "phonebooks":
        return [root, root / "phonebooks", path.parent]
    return [path.parent]


def _refuse_links(path: Path, *files: Path) -> None:
    """リンク越しに別の場所を読み書きしない。存在の確認や作成より先に呼ぶ。"""
    targets = [(folder, stat.S_ISDIR) for folder in _folders(path)] + [(file, stat.S_ISREG) for file in files]
    for target, is_expected in targets:
        if (
            target.is_symlink()
            or target.is_junction()
            or (os.path.lexists(target) and not is_expected(os.lstat(target).st_mode))
        ):
            raise PhonebookError(f"Refusing a phonebook path that is a link or not a plain file or folder: {target}")


@contextmanager
def _locked(path: Path):
    # 読取から置換までを一つの更新にし、同時実行による記録の消失を防ぐ。
    lock = path.with_name(f".{path.name}.lock")
    try:
        _refuse_links(path, path, lock)
        for folder in _folders(path):
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(folder, 0o700)
        with FileLock(lock, timeout=10, mode=0o600, fallback_to_soft=False):
            yield
    except Timeout as exc:
        raise PhonebookError("The phonebook is busy: no lock within 10 seconds") from exc
    except OSError as exc:
        raise PhonebookError(f"Cannot update the phonebook: {exc}") from exc


def _valid_url(url: str) -> bool:
    try:
        canonical(url)
    except PageError:
        return False
    return True


def read(path: Path | None = None) -> list[dict]:
    path = path or phonebook_path()
    try:
        _refuse_links(path, path)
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
        _refuse_links(path, path)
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
