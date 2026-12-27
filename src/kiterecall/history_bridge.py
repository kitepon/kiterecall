import json
from multiprocessing import AuthenticationError

from . import platforms
from .paths import data_dir


class HistoryError(RuntimeError):
    pass


def available() -> bool:
    """履歴接続のホストが要求へ応答できるか確認する。"""
    request = json.dumps({"type": "ping"}).encode("utf-8")
    try:
        reply = platforms.current().ask(data_dir(), request)
        return json.loads(reply).get("connected") is True
    except (AuthenticationError, EOFError, KeyError, OSError, TypeError, ValueError, json.JSONDecodeError):
        return False


def search(goal: str) -> list[dict]:
    try:
        request = json.dumps({"type": "search", "goal": goal}, ensure_ascii=False).encode("utf-8")
    except ValueError as exc:
        raise HistoryError(f"The goal cannot be encoded as UTF-8: {exc}") from exc
    try:
        reply = platforms.current().ask(data_dir(), request)
    except OSError as exc:
        raise HistoryError(f"Cannot connect to Chrome history: {exc}") from exc
    if not reply:
        raise HistoryError("The Chrome history connection closed")
    try:
        response = json.loads(reply)
        if response.get("error"):
            raise HistoryError(f"Chrome history search failed: {response['error']}")
        candidates = response["candidates"]
        if not isinstance(candidates, list):
            raise ValueError("candidates is not a list")
        return candidates
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise HistoryError("Chrome history returned an invalid response") from exc
