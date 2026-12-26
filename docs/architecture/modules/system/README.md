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
- Local IPC is reachable by the same user only.
- `BrowserSetupError` is defined here; OS adapters raise it for anything the user has to set up.
- `find_program(name)` returns an absolute path from `PATH`, never from the current directory, or `None`.
- `command_line(command)` returns what `subprocess` must be given to start it, `list[str] | str` (Windows: a `.cmd` / `.bat` is one string through the System32 `cmd.exe`).

Design: [docs/design.md](../../../design.md).
