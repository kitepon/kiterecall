"""MCPの標準入出力を1行ずつ中継し、道具を使う直前にだけ専用Chromeと中継をそろえる。"""

import json
import subprocess
import sys
import threading
from collections.abc import Callable


def serve(command: list[str] | str, env: dict, ready: Callable[[], bool], prepare: Callable[[], object]) -> int:
    child = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    lock = threading.Lock()

    def reply(line: bytes) -> None:
        with lock:
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()

    def forward(line: bytes) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            message = None
        items = message if isinstance(message, list) else [message]
        calls = [item for item in items if isinstance(item, dict) and item.get("method") == "tools/call"]
        if calls:
            try:
                if not ready():
                    prepare()
            except Exception as exc:  # どの失敗でも、呼び出しへ理由を返してサーバーは動き続ける。
                for call in calls:
                    if "id" in call:
                        result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
                        answer = {"jsonrpc": "2.0", "id": call["id"], "result": result}
                        reply((json.dumps(answer) + "\n").encode("utf-8"))
                rest = [item for item in items if item not in calls]
                if not rest:
                    return
                line = (json.dumps(rest) + "\n").encode("utf-8")
        child.stdin.write(line)
        child.stdin.flush()

    def pump_input() -> None:
        try:
            # sys.stdin ではなく自前の読み口を使う。子が先に終わった時、このスレッドが終了を妨げないようにする。
            with open(sys.stdin.fileno(), "rb", closefd=False) as source:
                for line in source:
                    forward(line)
        except OSError:
            pass
        finally:
            try:
                child.stdin.close()
                child.wait(timeout=10)
            except OSError:
                pass
            except subprocess.TimeoutExpired:
                child.kill()

    threading.Thread(target=pump_input, daemon=True).start()
    for line in child.stdout:
        reply(line)
    return child.wait()
