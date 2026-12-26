# KiteRecall

[日本語](README.md) · [Design](docs/design.md)

KiteRecall remembers where you have been and takes an AI agent back there. It picks an entry page from a per-project address book or from the history of its own dedicated Chrome and opens it in a background tab. The calling agent operates the page; a second call saves it if it was useful. macOS, Windows and Linux; callable from Claude Code, Codex, Cursor and Grok Build. **Preview.** Successor of `jev-bookmarks`.

```sh
kiterecall open 'Show the Example Domain page'
kiterecall ab snapshot          # or use the "kiterecall mcp" server (chrome-devtools-mcp)
kiterecall keep 'Show the Example Domain page' 'https://example.com/'
```

## Install

You need Python 3.12, `uv`, Git, Google Chrome, Node.js 22+ and a [TypeSafe](https://docs.typesafe.ai/) API key.

```sh
npm install -g kitetab
git clone https://github.com/kitepon/kiterecall.git
cd kiterecall
uv sync --locked
uv tool install --editable .
kiterecall install --typesafe-env /path/to/typesafe.env
kiterecall harness install
```

`typesafe.env` holds `TYPESAFE_API_KEY`, or `TYPESAFE_ANSWER_COMMAND` (request JSON on stdin, response JSON on stdout) to keep the key off the machine. Keep the checkout: the history extension loads from it. The dedicated Chrome does not share logins or history with your everyday Chrome; sign in there.

MCP registration: `{"command": "kiterecall", "args": ["mcp"]}`. Agents sharing a scope see each other's tabs; set `KITETAB_SCOPE` to separate them.

**From jev-bookmarks:** close the old dedicated Chrome, then run `kiterecall install`; the profile (logins, history) moves over. A project's `jev-bookmark/` folder is renamed on first use. Remove the old CLI with `uv tool uninstall jev-bookmarks`. `run` and `--browser-env` are gone.

## Data

The address book (`<git-root>/kiterecall/bookmarks.json`, ignored by Git) stores goal, full URL, title and time. TypeSafe receives the goal, up to 80 candidate titles with host/path, and on `keep` the host/path, title and up to 1800 characters of page text with e-mail addresses and numbers masked. Queries and fragments are not sent. `kiterecall uninstall` stops the relay and removes registrations, settings and skills; it keeps the dedicated profile and address books.

[CONTRIBUTING](CONTRIBUTING.md) · [SECURITY](SECURITY.md) · [MIT License](LICENSE)
