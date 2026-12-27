"""Windows: Chromeはレジストリに登録したパスからマニフェストを読み、履歴接続は名前付きパイプを使う。"""

import ctypes
import hashlib
import ntpath
import os
import re
import secrets
import subprocess
import sys
import threading
from collections.abc import Callable
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener
from pathlib import Path

from . import BrowserSetupError, communicate_or_kill

HOSTS_KEY = r"Software\Google\Chrome\NativeMessagingHosts"


def system32(name: str) -> str:
    """作業フォルダーの同名ファイルを選ばないよう、OSのプログラムは完全なパスで起動する。"""
    root = os.environ.get("SystemRoot", "")
    return ntpath.join(root if ntpath.splitdrive(root)[0] else r"C:\Windows", "System32", name)


def program_suffixes(name: str) -> tuple[str, ...]:
    extensions = os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD"
    suffixes = tuple(extension.lower() for extension in extensions.split(";") if extension)
    return ("",) if name.lower().endswith(suffixes) else suffixes


def split_command(line: str) -> list[str]:
    # shlex はWindowsのパスの区切りを消すので、OSの規則で分ける。
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.restype = ctypes.POINTER(ctypes.c_wchar_p)
    split.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    count = ctypes.c_int()
    values = split(line.strip(), ctypes.byref(count))
    if not values:
        raise ctypes.WinError()
    try:
        return values[: count.value]
    finally:
        local_free = ctypes.windll.kernel32.LocalFree
        local_free.argtypes = [ctypes.c_void_p]
        local_free(values)


def _batch_argument(value: str) -> str:
    """``cmd.exe`` が区切りや展開と読まない形にする。"""
    if value and not set(value) & set(' \t&|<>()^"%!,;='):
        return value
    # 引用符の直前と末尾の \ は倍にする。%cd:~,% は空に展開され、直前の % が文字のまま残る。
    value = re.sub(r'(\\*)("|$)', lambda found: found[1] * 2 + found[2] * 2, value)
    return '"' + value.replace("%", "%%cd:~,%") + '"'


def command_line(command: list[str]) -> list[str] | str:
    if not command[0].lower().endswith((".cmd", ".bat")):
        return command
    # npmの kitetab は .cmd。/s で外側の引用符だけを外させる。
    line = " ".join(_batch_argument(value) for value in command)
    return f'"{system32("cmd.exe")}" /d /e:on /v:off /s /c "{line}"'


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits), ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _job_for(process: subprocess.Popen) -> tuple[object, int | None]:
    """プロセスを、閉じると一家ごと止まるジョブへ入れる。できなければジョブは None。"""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    job = kernel32.CreateJobObjectW(None, None)
    if job:
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        # shortcut: 起動からジョブへ入れるまでに生まれた孫は外に残る。起こるなら、停止状態で起動する。
        if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) or not (
            kernel32.AssignProcessToJobObject(job, int(process._handle))
        ):
            kernel32.CloseHandle(job)
            job = None
    return kernel32, job


def run_bounded(command: list[str] | str, text: str, timeout: float) -> str:
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    kernel32, job = _job_for(process)

    def kill_tree() -> None:
        if job:
            kernel32.TerminateJobObject(job, 1)
            return
        try:
            subprocess.run(
                [system32("taskkill.exe"), "/F", "/T", "/PID", str(process.pid)],
                capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.TimeoutExpired):
            process.kill()

    try:
        return communicate_or_kill(process, text, timeout, kill_tree)
    finally:
        if job:
            kernel32.CloseHandle(job)


def data_dir() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "KiteRecall"


def legacy_data_dir() -> Path:
    return data_dir().with_name("JevBookmarks")


def manifest_dir(data_dir: Path) -> Path:
    return data_dir / "native-messaging"


def host_executable(root: Path) -> Path:
    if not (root / ".venv" / "Scripts" / "python.exe").is_file():
        raise BrowserSetupError(
            f"{root} has no .venv. Run `uv sync --locked` in the KiteRecall checkout "
            "and install it with `uv tool install --editable .`"
        )
    return root / "bin" / "native-host.cmd"


def register_host(manifest: Path) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{HOSTS_KEY}\{manifest.stem}") as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest))


def remove_ipc_dir(data_dir: Path) -> None:
    """名前付きパイプはフォルダーを残さない。"""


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
    # cmd.exe と子プロセスが、作業中のフォルダーからプログラムを選ばないようにする。
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    # 既定の文字コード（cp932）ではなくUTF-8で動かし、ハーネスへ返すJSONや読み書きするファイルをUTF-8にそろえる。
    if not sys.flags.utf8_mode:
        # -P: -m が作業中のフォルダーから読み込まないようにする。
        completed = subprocess.run([sys.executable, "-P", "-X", "utf8", "-m", "kiterecall.cli", *sys.argv[1:]])
        sys.exit(completed.returncode)


def chrome_executable() -> Path:
    roots = [os.environ.get(name) for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    for root in roots:
        if not root:
            continue
        candidate = Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if candidate.is_file():
            return candidate
    raise RuntimeError("Google Chrome was not found. Install it with the official installer")


def _child_environment() -> dict[str, str]:
    """長く動くChromeと中継へ渡す環境。TypeSafeのキーは渡さない。"""
    environment = {name: value for name, value in os.environ.items() if not name.upper().startswith("TYPESAFE_")}
    if home := os.environ.get("KITERECALL_HOME"):
        environment["KITERECALL_HOME"] = os.path.abspath(home)
    return environment


def _launch_with_wmi(command: list[str], window: bool) -> bool:
    line = command_line(command)
    # WMIが作るプロセスは呼び出し元の環境を引き継がないので、明示して渡す。
    hidden = "" if window else "ShowWindow=[uint16]0;"
    script = (
        "$e=[string[]](Get-ChildItem Env: | Where-Object Name -ne 'KITERECALL_LAUNCH' "
        "| ForEach-Object { $_.Name + '=' + $_.Value });"
        "$s=New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly "
        f"-Property @{{{hidden}EnvironmentVariables=$e}};"
        "$a=@{CommandLine=$env:KITERECALL_LAUNCH;CurrentDirectory=$env:KITERECALL_CWD;ProcessStartupInformation=$s};"
        "$r=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments $a; exit $r.ReturnValue"
    )
    try:
        completed = subprocess.run(
            [system32(r"WindowsPowerShell\v1.0\powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", script],
            env={
                **_child_environment(),
                "KITERECALL_LAUNCH": line if isinstance(line, str) else subprocess.list2cmdline(line),
                "KITERECALL_CWD": system32(""),
            },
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
                command_line(command),
                cwd=system32(""),
                env=_child_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            return
        except PermissionError:
            continue
    raise RuntimeError(f"Cannot start: {command[0]}")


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
            raise RuntimeError("The Chrome history host is already running")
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
        raise ConnectionError("The Chrome history host is not running") from exc
    try:
        with Client(_address(data_dir), family="AF_PIPE", authkey=authkey) as connection:
            connection.send_bytes(request)
            if not connection.poll(45):
                raise TimeoutError("The Chrome history host did not answer")
            return connection.recv_bytes(4_000_000).decode("utf-8")
    except (EOFError, AuthenticationError) as exc:
        raise ConnectionError(str(exc) or type(exc).__name__) from exc
