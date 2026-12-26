# run

```mermaid
graph LR
  CLI["cli"] --> R["runner"]
  R --> PB["phonebook"]
  R --> TS["typesafe"]
  CLI --> ST["settings"]
  CLI --> PB
  R --> C[["chrome: search, open_page, find_page"]]
  CLI --> C2[["chrome: prepare, status, register, relay, move_data_dir"]]
  CLI --> HS[["harness-skill: install, status, uninstall"]]
  CLI --> MS["mcp_stdio"] --> KT[["kitetab mcp / ab"]]
  CLI --> KT
  CLI --> S[["system"]]
```

## Contract

- `cli.main` prints JSON; a caught failure is `{status: error, code, message}` with exit 1. `ab` prepares and passes stdio through; `mcp` relays stdio lines and prepares before a `tools/call` when the dedicated Chrome or relay is down; both return the tool's exit code.
- `open` goes phonebook, history, open a background tab. `keep` reads the tab showing the URL and saves it only when judged useful (p >= 0.75). Neither operates pages.
- The phonebook is per Git project; updates are serialized by a native file lock and replaced atomically.

Design: [docs/design.md](../../../design.md).
