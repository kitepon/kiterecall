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
- `launch_detached(command)` starts a windowless process that outlives the caller, without `TYPESAFE_*`.
- `default_chrome_dirs()` lists the OS places of the everyday Chrome; `chrome_user_data_dir()` and `env_path()` in `paths` apply `KITETAB_CHROME_DIR` / `KITETAB_STATE_FILE`.
- `copy_sqlite_file(source, target)` copies a database another process may hold open (Windows: shared-mode `CreateFileW`).
- `BrowserSetupError` is defined here: unsupported OS and user setup failures.
- `find_program(name)` returns an absolute path from `PATH`, never from the current directory, or `None`.
- `run_bounded(command, text, timeout, env=None)` returns the command's stdout (`env` replaces the environment); a timeout or an interrupt kills the process tree before the pipes are drained. POSIX: the command stays in the caller's session and process group (`/dev/tty` prompts work; stopping the caller's group or closing its terminal stops it), and the descendants found through `ps` are killed; a descendant whose parent has already exited, or any grandchild when `ps` is unavailable, can remain. It returns within the timeout + <=2 s `ps` + <=2 s drain. Windows: a job object, else System32 `taskkill /T`.
- `command_line(command)` returns what `subprocess` must be given to start it, `list[str] | str` (Windows: a `.cmd` / `.bat` is one string through the System32 `cmd.exe`).

Design: [docs/design.md](../../../design.md).
