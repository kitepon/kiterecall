"""jev-bookmarks の端末共通データを一度だけ引き継ぐ。shortcut: 二つ先の版で削除する。"""

import os
from pathlib import Path

from . import browser, platforms
from .install import BrowserSetupError


def _chrome_running(profile: Path) -> bool:
    if browser.endpoint(profile) is not None:
        return True
    try:
        # macOSとLinuxのChromeは「ホスト名-PID」へのリンクを置く。Windowsは開いたファイルがあれば改名が失敗する。
        pid = int(os.readlink(profile / "SingletonLock").rsplit("-", 1)[1])
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, ValueError, IndexError):
        return False
    return True


def move_data_dir() -> bool:
    if os.environ.get("KITERECALL_HOME"):
        return False
    system = platforms.current()
    old, new = system.legacy_data_dir(), system.data_dir()
    if new.exists() or not old.is_dir():
        return False
    if _chrome_running(old / "chrome-profile"):
        profile = old / "chrome-profile"
        raise BrowserSetupError(f"Close the old dedicated Chrome ({profile}), then run install again")
    try:
        old.rename(new)
    except OSError as exc:
        raise BrowserSetupError(
            f"Cannot move {old} to {new}: {exc}. Stop the old Browser Harness daemon "
            "(browser_harness.daemon), then run install again"
        ) from exc
    return True
