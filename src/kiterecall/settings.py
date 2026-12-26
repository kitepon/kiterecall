import json
import os
from pathlib import Path

from .paths import data_dir, write_atomic

KEYS = {"TYPESAFE_API_KEY", "TYPESAFE_ANSWER_COMMAND"}


def settings_path() -> Path:
    return data_dir() / "settings.json"


def check_env_file(typesafe_env: Path) -> None:
    if not typesafe_env.is_file():
        raise FileNotFoundError(f"環境設定ファイルがありません: {typesafe_env}")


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
        raise FileNotFoundError("初期設定がありません。kiterecall install を実行してください")


def load_environment() -> None:
    require_installed()
    source = json.loads(settings_path().read_text(encoding="utf-8"))["typesafe_env"]
    for line in Path(source).read_text(encoding="utf-8").splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#") or "=" not in clean:
            continue
        key, value = clean.split("=", 1)
        key = key.removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        if key in KEYS and value:
            os.environ.setdefault(key, value)
