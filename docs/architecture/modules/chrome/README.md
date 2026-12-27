# chrome

```mermaid
graph LR
  RY["relay"] -->|"start, prove, probe"| KT[["shared kitetab relay"]] --> CH[["everyday Chrome"]]
  TAB["tab"] --> RY
  TAB --> KT
  HI["history"] -->|"lstat, copy"| DB[("profile History, -wal, -journal")]
  HI -->|"SQLite read"| TMP[("private temporary copy")]
```

## Contract

- `relay.ensure()` returns only when a relay that proves the `proofKey` answers, else `BrowserSetupError`. It never starts Chrome and nothing here stops the shared relay.
- `canonical(url)` is the one URL form compared by `keep` and `forget`.
- `open_page(url)` returns a background tab of the scope, or `PageError` with no tab left (a lost connection may leave it). `find_page(url)` reads the scope's tab showing that URL, or `PageError`.
- `search(goal)` returns at most 80 history candidates of one profile, `[]` when there is no history yet, or raises `HistoryError`. It never writes into the Chrome profile.

State tables: [docs/design.md](../../../design.md) 5.
