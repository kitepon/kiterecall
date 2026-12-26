# run

```mermaid
graph LR
  CLI[cli] --> R[runner]
  R --> PB[phonebook]
  R --> TS[typesafe]
  CLI --> ST[settings]
  CLI --> PB
  R --> C[[chrome: search, open_page, find_page]]
  CLI --> C2[[chrome: prepare, status, register, relay, move_data_dir]]
  CLI --> HS[[harness-skill: install, status, uninstall]]
  CLI --> KT[[kitetab mcp / ab]]
  run --> S[[system]]
```

## Contract

- `cli.main` prints JSON; a caught failure is `{status: error, code, message}` with exit 1. `mcp` / `ab` pass stdio and the exit code through.
- `open` goes phonebook, history, open a background tab. `keep` reads the tab showing the URL and saves it only when judged useful (p >= 0.75). Neither operates pages.
- The phonebook is per Git project; updates are serialized by a native file lock and replaced atomically.
