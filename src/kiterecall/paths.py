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
