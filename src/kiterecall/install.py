import base64
import hashlib
import json
from pathlib import Path

from . import platforms
from .paths import data_dir, write_atomic
from .platforms import BrowserSetupError

HOST_NAME = "dev.kitepon.kiterecall.history"
# shortcut: jev-bookmarks の登録の後片づけ。二つ先の版で削除する。
LEGACY_HOST_NAME = "ai.jevbookmarks.history"


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def extension_directory() -> Path:
    return project_root() / "extension"


def extension_id() -> str:
    """Chromeが ``extension/manifest.json`` の公開鍵から決める拡張ID。"""
    manifest = extension_directory() / "manifest.json"
    try:
        key = json.loads(manifest.read_text(encoding="utf-8"))["key"]
        digest = hashlib.sha256(base64.b64decode(key, validate=True)).digest()[:16]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BrowserSetupError(
            f"Cannot read the extension manifest {manifest}: {exc}. KiteRecall must run from its checkout: "
            "run `uv sync --locked` and `uv tool install --editable .` there"
        ) from exc
    return "".join(chr(ord("a") + value) for byte in digest for value in (byte >> 4, byte & 15))


def install_native_host() -> Path:
    system = platforms.current()
    directory = system.manifest_dir(data_dir())
    directory.mkdir(parents=True, exist_ok=True)
    host = system.host_executable(project_root())
    if not host.is_file():
        raise BrowserSetupError(f"The Native Messaging host is missing: {host}")
    target = directory / f"{HOST_NAME}.json"
    payload = {
        "name": HOST_NAME,
        "description": "KiteRecall history connection",
        "path": str(host),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{extension_id()}/"],
    }
    write_atomic(target, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    system.register_host(target)
    return target


def remove_legacy_native_host() -> None:
    """データと一緒に移った、古い場所を指す登録を消す。"""
    system = platforms.current()
    (system.manifest_dir(data_dir()) / f"{LEGACY_HOST_NAME}.json").unlink(missing_ok=True)
    system.unregister_host(LEGACY_HOST_NAME, [system.legacy_data_dir(), data_dir(), project_root()])


def uninstall_native_host() -> None:
    system = platforms.current()
    (system.manifest_dir(data_dir()) / f"{HOST_NAME}.json").unlink(missing_ok=True)
    system.unregister_host(HOST_NAME)
    remove_legacy_native_host()
