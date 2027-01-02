# run

See [module.c4](module.c4) for ports, parts, stores, connections, and flows.

## Contract

- `cli.main` prints JSON; a caught failure is `{status: error, code, message}` with exit 1. `ab` ensures the relay and passes stdio through; `mcp` relays stdio lines and ensures the relay before a `tools/call` when it is down; both return the tool's exit code.
- `open` goes phonebook, history, open a background tab. `keep` reads the tab showing the URL and saves it only when judged useful (p >= 0.75). Neither operates pages.
- The phonebook is per Git project but stored outside its worktree, at `data_dir()/phonebooks/<sha256(normcase(git root))>/bookmarks.json`; nothing inside the project is read or written. Its folders and files are refused (`PhonebookError`) when linked or of the wrong type. Updates are serialized by a native file lock and replaced atomically.

Design: [docs/design.md](../../../design.md).
