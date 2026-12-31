# KiteRecall

[![CI](https://github.com/kitepon/kiterecall/actions/workflows/ci.yml/badge.svg)](https://github.com/kitepon/kiterecall/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> A CLI that remembers the pages you have visited and takes your AI agent back to them.

[日本語](README.md) · **English** · [Design](docs/design.md)

KiteRecall remembers where you have been and takes an AI agent back there. It picks an entry page from a per-project phonebook or from the history of the Chrome you already use and opens it in a background tab. The calling agent operates the page; a second call saves it if it was useful. macOS, Windows and Linux; callable from Claude Code, Codex, Cursor and Grok Build. **Preview.** Successor of `jev-bookmarks`.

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
    B -->|"no candidate"| C["Chrome history"]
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
| `mcp` | MCP server (`chrome-devtools-mcp`) for the opened tabs |
| `ab <args...>` | runs an `agent-browser` command, starting the relay if needed (KiteTab 0.x) |
| `install [--typesafe-env <file>]` | sets up the machine; without the option the env file of the current or jev-bookmarks settings is reused |
| `uninstall` | removes settings and skills (keeps Chrome, the shared relay and phonebooks) |
| `harness install [harness...]` | adds the skill to `claude`, `codex`, `cursor`, `grok` (default: all detected) |
| `harness status` | shows the skill state of each harness |
| `status` | Chrome history and relay state |
| `list` | shows the project phonebook |
| `forget <url>` | removes a URL from the phonebook |

## Install

You need Python 3.12+, `uv`, Git, Google Chrome, Node.js 22+, [KiteTab](https://github.com/kitepon/kitetab) 0.1.3 or newer (1.0 is supported) and a [TypeSafe](https://docs.typesafe.ai/) API key.

```sh
npm install -g kitetab@latest
git clone https://github.com/kitepon/kiterecall.git
cd kiterecall
uv export --locked --no-dev --no-emit-project -o dist/constraints.txt
uv tool install --editable . --constraints dist/constraints.txt
kiterecall install --typesafe-env /path/to/typesafe.env
kiterecall harness install
```

`typesafe.env` holds `TYPESAFE_API_KEY`, or `TYPESAFE_ANSWER_COMMAND` (request JSON on stdin, response JSON on stdout) to keep the key off the machine.

KiteRecall uses the Google Chrome you already use, with its history and sign-ins. How it connects depends on the KiteTab version. KiteTab 1.0 or newer uses the KiteTab extension: run `npx kitetab@latest setup` once, agree in the KiteTab popup, and keep that Chrome open; KiteRecall starts no relay. KiteTab 0.x uses remote debugging: once, open `chrome://inspect/#remote-debugging` and turn it on, and click **Allow** when Chrome asks; the relay is KiteTab's, shared with other KiteTab users, and started when needed. What follows about the relay applies to KiteTab 0.x. `KITETAB_CHROME_DIR` (absolute path) names another Chrome user data directory. A running shared relay keeps the Chrome it was started with. After changing the value, set it everywhere `kiterecall` is started (MCP registrations included), restart any running `kiterecall mcp`, then end the `kitetab relay` process or reboot; the next command starts it with the new value. If KiteTab is installed as a service, run its installer again with the same value. `KITERECALL_CHROME_PROFILE` names the profile folder whose history is read (default: the last used one), `KITETAB_STATE_FILE` the relay's endpoint file.

MCP registration: `{"command": "kiterecall", "args": ["mcp"]}`. Agents sharing a scope see each other's tabs; set `KITETAB_SCOPE` to separate them.

**From jev-bookmarks:** `kiterecall install` reuses the env file of its settings. A project's `jev-bookmark/` folder is not read. Remove the old CLI with `uv tool uninstall jev-bookmarks`. The old dedicated Chrome profile is not used (nor deleted). `run` and `--browser-env` are gone.

## Data

Each project's phonebook lives in KiteRecall's own data folder, `phonebooks/<hash of the project path>/bookmarks.json` (`kiterecall status` shows `phonebooks`). Nothing in the worktree is read or written, so a phonebook shipped in a cloned repository is ignored. A `<git-root>/kiterecall/` phonebook from 0.4.0 or earlier is not imported; save those pages again with `keep`. Moving a project starts an empty phonebook. It stores goal, full URL, title and time. TypeSafe receives the goal, up to 80 candidate titles with host/path, and on `keep` the host/path, the title, and up to 1800 characters of page text. In that page text, e-mail addresses and every run of digits are masked; titles and paths are sent as they are. Queries and fragments are not sent. History is read from a temporary copy of Chrome's `History` file, deleted afterwards. If KiteRecall is force-killed while reading, the copy can remain in the temporary folder; KiteRecall removes it the next time it reads history, 10 minutes or more later. `kiterecall uninstall` removes settings and skills; it keeps Chrome, the shared relay and phonebooks.

[CONTRIBUTING](CONTRIBUTING.md) · [SECURITY](SECURITY.md) · [CHANGELOG](CHANGELOG.md) · [MIT License](LICENSE). Made by [kitepon.dev](https://kitepon.dev/).
