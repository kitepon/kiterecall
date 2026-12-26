"""Windows: Chromeはレジストリに登録したパスからマニフェストを読み、履歴接続は名前付きパイプを使う。"""

import hashlib
import os
import secrets
import subprocess
import sys
import threading
from collections.abc import Callable
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener
from pathlib import Path

HOSTS_KEY = r"Software\Google\Chrome\NativeMessagingHosts"


def data_dir() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "KiteRecall"


def legacy_data_dir() -> Path:
    return data_dir().with_name("JevBookmarks")


def manifest_dir(data_dir: Path) -> Path:
    return data_dir / "native-messaging"


def host_executable(root: Path) -> Path:
    if not (root / ".venv" / "Scripts" / "python.exe").is_file():
        raise RuntimeError("プロジェクトの .venv がありません。uv sync --locked を実行してください")
    return root / "bin" / "native-host.cmd"


def register_host(manifest: Path) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{HOSTS_KEY}\{manifest.stem}") as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest))


def unregister_host(name: str, only_inside: list[Path] | None = None) -> None:
    import winreg

    subkey = rf"{HOSTS_KEY}\{name}"
    try:
        if only_inside is not None:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
                target = Path(winreg.QueryValueEx(key, "")[0])
            if not any(target.is_relative_to(directory) for directory in only_inside):
                return
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, subkey)
    except FileNotFoundError:
        pass


def prepare_process() -> None:
    # 既定の文字コード（cp932）ではなくUTF-8で動かし、ハーネスへ返すJSONや読み書きするファイルをUTF-8にそろえる。
    if not sys.flags.utf8_mode:
        completed = subprocess.run([sys.executable, "-X", "utf8", "-m", "kiterecall.cli", *sys.argv[1:]])
        sys.exit(completed.returncode)


def chrome_executable() -> Path:
    roots = [os.environ.get(name) for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    for root in roots:
        if not root:
            continue
        candidate = Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if candidate.is_file():
            return candidate
    raise RuntimeError("Google Chromeがありません。公式インストーラーで導入してください")


def _command_line(command: list[str]) -> str:
    line = subprocess.list2cmdline(command)
    if command[0].lower().endswith((".cmd", ".bat")):
        # npmの kitetab は .cmd。/s で外側の引用符だけを外させ、空白を含む道を保つ。
        return f'cmd.exe /d /s /c "{line}"'
    return line


def _launch_with_wmi(command: list[str], window: bool) -> bool:
    script = (
        "$a=@{CommandLine=$env:KITERECALL_LAUNCH};"
        + ("" if window else
           "$a.ProcessStartupInformation=New-CimInstance -ClassName Win32_ProcessStartup "
           "-Property @{ShowWindow=[uint16]0} -ClientOnly;")
        + "$r=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments $a; exit $r.ReturnValue"
    )
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env={**os.environ, "KITERECALL_LAUNCH": _command_line(command)},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def launch_detached(command: list[str], window: bool) -> None:
    # ハーネスによってはコマンドの終了時に子孫プロセスをまとめて止める（Grok Build）。WMIに作らせた
    # プロセスは呼び出し元の子孫にもジョブにも入らず、同じログオンセッションで開く。
    if _launch_with_wmi(command, window):
        return
    detached = subprocess.CREATE_NEW_PROCESS_GROUP | (
        subprocess.DETACHED_PROCESS if window else subprocess.CREATE_NO_WINDOW
    )
    # WMIが使えない時は直接起動する。SSHなどのジョブから抜けられるなら抜ける。
    for flags in (detached | subprocess.CREATE_BREAKAWAY_FROM_JOB, detached):
        try:
            subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            return
        except PermissionError:
            continue
    raise RuntimeError(f"起動できませんでした: {command[0]}")


def _identity(data_dir: Path) -> str:
    return hashlib.sha256(str(data_dir.resolve()).encode()).hexdigest()[:12]


def _address(data_dir: Path) -> str:
    user = hashlib.sha256(os.environ.get("USERNAME", "").encode()).hexdigest()[:8]
    return rf"\\.\pipe\kiterecall-{user}-{_identity(data_dir)}"


def _key_path(data_dir: Path) -> Path:
    """名前付きパイプの相互認証鍵。ホストの稼働中だけ存在する。"""
    return data_dir / "run" / "history.key"


def _write_key(data_dir: Path) -> bytes:
    """同じユーザーのコマンドだけが読める場所へ、この起動限りの鍵を置く。"""
    path = _key_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            with Client(_address(data_dir), family="AF_PIPE", authkey=path.read_bytes()):
                pass
        except (OSError, EOFError, AuthenticationError):
            path.unlink()
        else:
            raise RuntimeError("Chrome履歴のホストが既に稼働しています")
    authkey = secrets.token_bytes(32)
    with open(path, "xb") as handle:
        handle.write(authkey)
    return authkey


def _serve_client(answer: Callable[[bytes], bytes], connection) -> None:
    with connection:
        try:
            raw = connection.recv_bytes(64_000)
        except (OSError, EOFError):
            return
        try:
            connection.send_bytes(answer(raw))
        except OSError:
            pass


def _accept(answer: Callable[[bytes], bytes], listener: Listener, closing: threading.Event) -> None:
    while not closing.is_set():
        try:
            connection = listener.accept()
        except (OSError, EOFError, AuthenticationError):
            continue
        threading.Thread(target=_serve_client, args=(answer, connection), daemon=True).start()


def serve(data_dir: Path, answer: Callable[[bytes], bytes], pump: Callable[[], None]) -> None:
    authkey = _write_key(data_dir)
    closing = threading.Event()
    try:
        listener = Listener(_address(data_dir), family="AF_PIPE", authkey=authkey)
        threading.Thread(target=_accept, args=(answer, listener, closing), daemon=True).start()
        try:
            pump()
        finally:
            closing.set()
            listener.close()
    finally:
        _key_path(data_dir).unlink(missing_ok=True)


def ask(data_dir: Path, request: bytes) -> str:
    try:
        authkey = _key_path(data_dir).read_bytes()
    except FileNotFoundError as exc:
        raise ConnectionError("Chrome履歴のホストが起動していません") from exc
    try:
        with Client(_address(data_dir), family="AF_PIPE", authkey=authkey) as connection:
            connection.send_bytes(request)
            if not connection.poll(45):
                raise TimeoutError("Chrome履歴のホストが応答しませんでした")
            return connection.recv_bytes(4_000_000).decode("utf-8")
    except (EOFError, AuthenticationError) as exc:
        raise ConnectionError(str(exc) or type(exc).__name__) from exc
