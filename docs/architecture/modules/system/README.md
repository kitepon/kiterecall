# system

```mermaid
graph LR
  P[paths] --> OS[platforms]
  OS --> L[linux, macos, posix]
  OS --> W[windows]
```

## Contract

- One file per OS; common code does not branch on the OS.
- `data_dir()` is overridden by `KITERECALL_HOME`.
- `launch_detached` starts a process that outlives the caller.
- Local IPC is reachable by the same user only.
