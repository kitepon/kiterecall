# chrome

```mermaid
graph LR
  BR["browser"] --> CH[["dedicated Chrome"]]
  BR --> RY["relay"] --> KT[["kitetab relay"]] --> CH
  TAB["tab"] --> KT
  CH --> EXT["extension"]
  EXT -->|"Native Messaging"| NH["native_host, bin"]
  HB["history_bridge"] -->|"socket or pipe"| NH
  IN["install"] --> M[("host manifest")]
  MG["migrate"] --> DD[("old data dir")]
```

## Contract

- `prepare` returns only when the dedicated Chrome, the history connection and the relay answer, else `BrowserSetupError`.
- `relay.ensure` never starts Chrome; `relay.stop` is idempotent.
- `canonical(url)` is the one URL form compared by `keep` and `forget`.
- `open_page(url)` returns a background tab of the scope, or `PageError` with no tab left. `find_page(url)` reads the scope's tab showing that URL, or `PageError`.
- `search(goal)` returns at most 80 history candidates or raises `HistoryError`.
- The native host serves only the dedicated extension origin. The profile is never deleted.

State tables: [docs/design.md](../../../design.md) 5 and 7.
