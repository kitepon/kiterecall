# chrome

See [module.c4](module.c4) for ports, parts, stores, connections, and flows.

## Contract

- `relay.ensure()` returns only when a relay or extension host that proves the `proofKey` answers, else `BrowserSetupError`. It never starts Chrome. With `kitetab` 1.0.0 or newer, or an endpoint file of `mode: "extension"`, it starts, stops and deletes nothing. It stops a relay only when that relay is older than KiteRecall supports (and the private relay of an earlier preview), and before stopping an older one it checks that the `kitetab` on `PATH` is new enough.
- `canonical(url)` is the one URL form compared by `keep` and `forget`.
- `open_page(url)` returns a background tab of the scope, or `PageError` with no tab left (a lost connection may leave it). `find_page(url)` reads the scope's tab showing that URL, or `PageError`.
- `search(goal)` returns at most 80 history candidates of one profile, `[]` when there is no history yet, or raises `HistoryError`. It never writes into the Chrome profile.

State tables: [docs/design.md](../../../design.md) 5.
