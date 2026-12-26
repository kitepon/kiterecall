import json
import sys
import threading
import uuid

from . import platforms
from .install import extension_id
from .paths import data_dir


class Bridge:
    def __init__(self):
        self.pending: dict[str, tuple[threading.Event, list[dict]]] = {}
        self.pending_lock = threading.Lock()
        self.output_lock = threading.Lock()

    def send(self, payload: dict) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if len(encoded) > 1_000_000:
            raise ValueError("Native Messaging send limit exceeded")
        with self.output_lock:
            sys.stdout.buffer.write(len(encoded).to_bytes(4, sys.byteorder))
            sys.stdout.buffer.write(encoded)
            sys.stdout.buffer.flush()

    def forward(self, goal: str) -> dict:
        request_id = uuid.uuid4().hex
        event = threading.Event()
        result: list[dict] = []
        with self.pending_lock:
            self.pending[request_id] = (event, result)
        try:
            self.send({"id": request_id, "type": "search", "goal": goal})
            if not event.wait(40):
                return {"error": "The Chrome extension did not answer the history search"}
            return result[0]
        finally:
            with self.pending_lock:
                self.pending.pop(request_id, None)

    def receive(self, payload: dict) -> None:
        request_id = payload.get("id")
        with self.pending_lock:
            pending = self.pending.get(request_id)
        if pending:
            event, result = pending
            result.append(payload)
            event.set()


def answer(bridge: Bridge, raw: bytes) -> bytes:
    try:
        request = json.loads(raw)
        if request.get("type") == "ping":
            response = {"connected": True}
        elif request.get("type") == "search" and isinstance(request.get("goal"), str):
            response = bridge.forward(request["goal"])
        else:
            raise ValueError("Invalid history search request")
    except (json.JSONDecodeError, ValueError, OSError) as exc:
        response = {"error": str(exc)}
    return json.dumps(response, ensure_ascii=False).encode("utf-8")


def _read_exact(length: int) -> bytes | None:
    parts = bytearray()
    while len(parts) < length:
        chunk = sys.stdin.buffer.read(length - len(parts))
        if not chunk:
            return None
        parts.extend(chunk)
    return bytes(parts)


def _read_native_messages(bridge: Bridge) -> None:
    while True:
        header = _read_exact(4)
        if header is None:
            break
        length = int.from_bytes(header, sys.byteorder)
        if length > 64 * 1024 * 1024:
            raise RuntimeError("Native Messaging receive limit exceeded")
        raw = _read_exact(length)
        if raw is None:
            break
        bridge.receive(json.loads(raw))


def main() -> None:
    # 専用Chromeの拡張以外には履歴接続を開かない。
    if sys.argv[1:2] != [f"chrome-extension://{extension_id()}/"]:
        sys.exit(1)
    bridge = Bridge()
    platforms.current().serve(data_dir(), lambda raw: answer(bridge, raw), lambda: _read_native_messages(bridge))


if __name__ == "__main__":
    main()
