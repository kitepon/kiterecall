# KiteRecall

[![CI](https://github.com/kitepon/kiterecall/actions/workflows/ci.yml/badge.svg)](https://github.com/kitepon/kiterecall/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> A CLI that remembers the pages you have visited and takes your AI agent back to them.

[日本語](README.md) · **English** · [Design](docs/design.md)

KiteRecall remembers where you have been and takes an AI agent back there. It picks an entry page from a per-project phonebook or from the history of its own dedicated Chrome and opens it in a background tab. The calling agent operates the page; a second call saves it if it was useful. macOS, Windows and Linux; callable from Claude Code, Codex, Cursor and Grok Build. **Preview.** Successor of `jev-bookmarks`.

## Usage

Run these inside the target Git project.

```sh
kiterecall open 'Show the Example Domain page'
# -> {"status": "opened", "source": "history", "tab": "...", "page": {"url": "https://example.com/", ...}}

# operate the opened tab (the "kiterecall mcp" server, or agent-browser)
kiterecall ab snapshot

kiterecall keep 'Show the Example Domain page' 'https://example.com/'
# -> {"status": "kept", "useful": true, "saved": true, ...}
```

```mermaid
flowchart LR
    A["Goal"] --> B["Project phonebook"]
    B -->|"no candidate"| C["Dedicated Chrome history"]
    B --> D["Jev picks the entry URL"]
    C --> D
    D --> E["Open in a background tab"]
    E --> F["Calling agent operates it"]
    F --> G{"keep: does Jev judge it useful?"}
    G -->|"yes"| H["Save to phonebook"]
    G -->|"no"| I["Do not save"]
```

## Commands

| Command | What it does |
| --- | --- |
| `open '<goal>'` | picks an entry page and opens it in a background tab; `no_entry` (no tab) when nothing matches |
| `keep '<goal>' '<url>'` | reads the tab showing that URL and saves it if useful; the tab stays open |
| `mcp` | MCP server (`chrome-devtools-mcp`) for the opened tabs; Chrome starts at the first tool call |
| `ab <args...>` | runs an `agent-browser` command, starting the dedicated Chrome if needed |
| `install [--typesafe-env <file>]` | sets up the machine; without the option the env file of the current or jev-bookmarks settings is reused |
| `uninstall` | removes the relay, registrations, settings and skills (keeps the dedicated profile and phonebooks) |
| `harness install [harness...]` | adds the skill to `claude`, `codex`, `cursor`, `grok` (default: all detected) |
| `harness status` | shows the skill state of each harness |
| `status` | dedicated Chrome, history connection and relay state |
| `list` | shows the project phonebook |
| `forget <url>` | removes a URL from the phonebook |

## Install

You need Python 3.12+, `uv`, Git, Google Chrome, Node.js 22+, [KiteTab](https://github.com/kitepon/kitetab) 0.1.1 or newer and a [TypeSafe](https://docs.typesafe.ai/) API key.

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

The phonebook (`<git-root>/kiterecall/bookmarks.json`, ignored by Git) stores goal, full URL, title and time. TypeSafe receives the goal, up to 80 candidate titles with host/path, and on `keep` the host/path, the title, and up to 1800 characters of page text. In that page text, e-mail addresses and every run of digits are masked; titles and paths are sent as they are. Queries and fragments are not sent. `kiterecall uninstall` stops the relay and removes registrations, settings and skills; it keeps the dedicated profile and phonebooks.

[CONTRIBUTING](CONTRIBUTING.md) · [SECURITY](SECURITY.md) · [CHANGELOG](CHANGELOG.md) · [MIT License](LICENSE). Made by [kitepon.dev](https://kitepon.dev/).
