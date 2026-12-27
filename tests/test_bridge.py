import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from kiterecall import history_bridge
from kiterecall.install import extension_id


def test_native_bridge_round_trip_with_extension_response(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path))
    process = subprocess.Popen(
        [sys.executable, "-m", "kiterecall.native_host", f"chrome-extension://{extension_id()}/"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "KITERECALL_HOME": str(tmp_path)},
    )
    try:
        deadline = time.monotonic() + 5
        while not history_bridge.available() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert history_bridge.available()

        received = []

        def query():
            received.append(history_bridge.search("口座一覧"))

        worker = threading.Thread(target=query)
        worker.start()
        header = process.stdout.read(4)
        length = int.from_bytes(header, sys.byteorder)
        request = json.loads(process.stdout.read(length))
        assert request["type"] == "search"
        assert request["goal"] == "口座一覧"
        response = {"id": request["id"], "candidates": [{"url": "https://example.com/accounts", "title": "口座一覧"}]}
        raw = json.dumps(response, ensure_ascii=False).encode("utf-8")
        process.stdin.write(len(raw).to_bytes(4, sys.byteorder) + raw)
        process.stdin.flush()
        worker.join(timeout=5)
        assert not worker.is_alive()
        assert received[0][0]["url"] == "https://example.com/accounts"
    finally:
        process.stdin.close()
        process.wait(timeout=5)
        assert process.returncode == 0, process.stderr.read().decode()
    assert not history_bridge.available()
    if sys.platform != "win32":  # Windowsの名前付きパイプはフォルダーを持たない
        from kiterecall.platforms import posix

        assert not posix.socket_path(tmp_path).parent.exists()


def test_native_host_refuses_a_foreign_extension(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KITERECALL_HOME", str(tmp_path))
    completed = subprocess.run(
        [sys.executable, "-m", "kiterecall.native_host", "chrome-extension://nbheglfcinjedkfjafpleaipcnppbnan/"],
        input=b"",
        capture_output=True,
        env={**os.environ, "KITERECALL_HOME": str(tmp_path)},
        timeout=10,
    )
    assert completed.returncode == 1
    assert not history_bridge.available()
