# system

```mermaid
graph LR
  P["paths"] --> OS["platforms"]
  OS --> L["linux, macos, posix"]
  OS --> W["windows"]
```

## Contract

- One file per OS; common code does not branch on the OS.
- `data_dir()` is overridden by `KITERECALL_HOME`.
- `launch_detached` starts a process that outlives the caller.
- Local IPC is reachable by the same user only. `remove_ipc_dir` removes its empty socket directory (nothing to do on Windows).
- `BrowserSetupError` is defined here. OS adapters raise it for a missing checkout or unsupported OS; a failure to find or start Chrome or to serve the history connection is a `RuntimeError`, which the chrome module turns into `BrowserSetupError` or a failed request.
- `find_program(name)` returns an absolute path from `PATH`, never from the current directory, or `None`.
- `run_bounded(command, text, timeout)` returns the command's stdout; a timeout or an interrupt kills the process tree before the pipes are drained. POSIX: the command stays in the caller's session and process group (`/dev/tty` prompts work; stopping the caller's group or closing its terminal stops it), and the descendants found through `ps` are killed; a descendant whose parent has already exited, or any grandchild when `ps` is unavailable, can remain. It returns within the timeout + <=2 s `ps` + <=2 s drain. Windows: a job object, else System32 `taskkill /T`.
- `command_line(command)` returns what `subprocess` must be given to start it, `list[str] | str` (Windows: a `.cmd` / `.bat` is one string through the System32 `cmd.exe`).

Design: [docs/design.md](../../../design.md).
