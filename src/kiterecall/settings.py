import json
import os
import re
from pathlib import Path

from . import platforms
from .paths import data_dir, write_atomic

KEYS = {"TYPESAFE_API_KEY", "TYPESAFE_ANSWER_COMMAND"}
FIX = "run `kiterecall install --typesafe-env <FILE>`"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def _unquote(value: str) -> str:
    """値の全体を囲む一組の引用符だけを外す。コマンド内の引用符は split_command が解釈する。"""
    quote = value[:1]
    if quote in ('"', "'") and len(value) > 1 and value.endswith(quote):
        inner = value[1:-1]
        # 空白を含む実在のファイルを囲む引用符は、コマンドの引数分けに要るので残す。
        path_with_space = " " in inner and Path(inner).is_file()
        if not path_with_space and not re.search(rf"(?<!\\){quote}", inner):
            return inner
    return value


def check_env_file(typesafe_env: Path) -> dict[str, str]:
    """環境ファイルから判定用の値を読む。読めないか、値が一つも無ければ直し方を示して失敗する。"""
    try:
        lines = typesafe_env.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise platforms.BrowserSetupError(f"Cannot read the env file {typesafe_env}: {exc}. Fix it or {FIX}") from exc
    values = {}
    for line in lines:
        clean = line.strip()
        if not clean or clean.startswith("#") or "=" not in clean:
            continue
        key, value = clean.split("=", 1)
        key = key.removeprefix("export ").strip()
        value = _unquote(value.strip())
        if key in KEYS and value:
            values[key] = value
    if not values:
        raise platforms.BrowserSetupError(
            f"{typesafe_env} defines neither TYPESAFE_API_KEY nor TYPESAFE_ANSWER_COMMAND. Add one or {FIX}"
        )
    return values


def saved_env_path(path: Path) -> Path:
    try:
        return Path(json.loads(path.read_text(encoding="utf-8"))["typesafe_env"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise platforms.BrowserSetupError(f"Cannot read {path}: {exc}. To rewrite it, {FIX}") from exc


def known_env_path() -> Path:
    """``--typesafe-env`` の省略時に使う、今か jev-bookmarks の設定が指す環境ファイル。"""
    candidates = [settings_path()]
    if not os.environ.get("KITERECALL_HOME"):
        candidates.append(platforms.current().legacy_data_dir() / "settings.json")
    for path in candidates:
        if path.is_file():
            return saved_env_path(path)
    raise platforms.BrowserSetupError(f"No env file is known yet: {FIX}")


def save_env_path(typesafe_env: Path) -> Path:
    check_env_file(typesafe_env)
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    payload = {"typesafe_env": str(typesafe_env.resolve())}
    write_atomic(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return path


def require_installed() -> None:
    if not settings_path().is_file():
        raise platforms.BrowserSetupError("KiteRecall is not set up: run `kiterecall install --typesafe-env <FILE>`")


def load_environment() -> None:
    require_installed()
    for key, value in check_env_file(saved_env_path(settings_path())).items():
        os.environ.setdefault(key, value)
