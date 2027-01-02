# harness-skill

See [module.c4](module.c4) for ports, parts, stores, connections, and flows.

## Contract

- `install(names)` is repeatable and never changes a skill without the managed marker (`HarnessError`); it removes the managed `jev-bookmarks` skill of the same harness.
- `status()` is read-only. `uninstall()` removes only skills carrying our markers.

Design: [docs/design.md](../../../design.md).
