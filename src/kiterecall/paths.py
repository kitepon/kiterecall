import os
import tempfile
from pathlib import Path

from . import platforms


def data_dir() -> Path:
    override = os.environ.get("KITERECALL_HOME")
    if override:
        # 子プロセスは別の作業フォルダーで起動するので、絶対パスにする。
        return Path(override).expanduser().absolute()
    return platforms.current().data_dir()


def env_path(name: str) -> Path | None:
    """環境変数が指す絶対パス（``~`` は展開する）。未設定は None、空や相対パスは ``BrowserSetupError``。"""
    value = os.environ.get(name)
    if value is None:
        return None
    path = Path(value).expanduser()
    if not value or not os.path.isabs(path):
        raise platforms.BrowserSetupError(f"{name} must be an absolute path, not {value!r}")
    return path


def chrome_user_data_dir() -> Path:
    """普段使うChromeのユーザーデータの場所。履歴の読取と新規中継の起動に使う（既に動いている共有中継は起動時の場所を使い続ける）。"""
    chosen = env_path("KITETAB_CHROME_DIR")
    if chosen:
        return chosen
    candidates = platforms.current().default_chrome_dirs()
    return next((path for path in candidates if path.is_dir()), candidates[0])


def write_atomic(path: Path, data: bytes, mode: int = 0o600) -> None:
    """同じディレクトリの一時ファイルから置き換える。親ディレクトリは呼び出し元が用意する。"""
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, mode)
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
