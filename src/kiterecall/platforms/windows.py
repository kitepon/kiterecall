"""Windows。"""

import ctypes
import ntpath
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import communicate_or_kill, without_typesafe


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


def run_bounded(command: list[str] | str, text: str, timeout: float, env: dict[str, str] | None = None) -> str:
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env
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


def _local_app_data() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")


def data_dir() -> Path:
    return _local_app_data() / "KiteRecall"


def legacy_data_dir() -> Path:
    return data_dir().with_name("JevBookmarks")


def default_chrome_dirs() -> list[Path]:
    return [_local_app_data() / "Google" / "Chrome" / "User Data"]


def copy_sqlite_file(source: Path, target: Path) -> None:
    """Chromeが開いたままのファイルを、書き込みや削除を妨げずに読む。"""
    import msvcrt

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    # GENERIC_READ、FILE_SHARE_READ | WRITE | DELETE、OPEN_EXISTING、FILE_ATTRIBUTE_NORMAL
    handle = kernel32.CreateFileW(str(source), 0x80000000, 0x7, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    with open(msvcrt.open_osfhandle(handle, os.O_RDONLY), "rb") as reading, open(target, "wb") as writing:
        shutil.copyfileobj(reading, writing)


def prepare_process() -> None:
    # cmd.exe と子プロセスが、作業中のフォルダーからプログラムを選ばないようにする。
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    # 既定の文字コード（cp932）ではなくUTF-8で動かし、ハーネスへ返すJSONや読み書きするファイルをUTF-8にそろえる。
    if not sys.flags.utf8_mode:
        # -P: -m が作業中のフォルダーから読み込まないようにする。
        completed = subprocess.run([sys.executable, "-P", "-X", "utf8", "-m", "kiterecall.cli", *sys.argv[1:]])
        sys.exit(completed.returncode)


def _child_environment() -> dict[str, str]:
    """長く動く中継へ渡す環境。TypeSafeのキーは渡さない。"""
    environment = without_typesafe(os.environ)
    if home := os.environ.get("KITERECALL_HOME"):
        environment["KITERECALL_HOME"] = os.path.abspath(home)
    return environment


def _launch_with_wmi(command: list[str]) -> bool:
    line = command_line(command)
    # WMIが作るプロセスは呼び出し元の環境を引き継がないので、明示して渡す。
    script = (
        "$e=[string[]](Get-ChildItem Env: | Where-Object Name -ne 'KITERECALL_LAUNCH' "
        "| ForEach-Object { $_.Name + '=' + $_.Value });"
        "$s=New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly "
        "-Property @{ShowWindow=[uint16]0;EnvironmentVariables=$e};"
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


def launch_detached(command: list[str]) -> None:
    # ハーネスによってはコマンドの終了時に子孫プロセスをまとめて止める（Grok Build）。WMIに作らせた
    # プロセスは呼び出し元の子孫にもジョブにも入らず、同じログオンセッションで開く。
    if _launch_with_wmi(command):
        return
    detached = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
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
