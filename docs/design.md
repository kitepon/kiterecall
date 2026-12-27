# KiteRecall: target design

KiteRecall remembers where you have been and takes an agent back there. It picks an entry page from a project phonebook or from the history of its own dedicated Chrome, opens it in a background tab, and, in a second call, saves the page the agent ended on if Jev judges it useful.

KiteRecall does **not** operate pages: no operation loop, no text model. The calling agent operates the tab with `chrome-devtools-mcp` (primary) or `agent-browser` (CLI), both through the KiteTab relay.

Successor of `jev-bookmarks`.

## 1. Function diagram

```mermaid
graph LR
  AI["Calling agent"]
  subgraph KiteRecall
    CLI["cli"] --> R["run: open / keep"]
    R --> PB["phonebook"]
    R --> TS["typesafe"]
    R --> CH["chrome: prepare / tab / history"]
    CLI --> HS["harness-skill"]
    CH --> SY["system: OS adapter"]
    EXT["history extension"] -->|"Native Messaging"| NH["native host"]
    CH -->|"socket / pipe"| NH
  end
  AI -->|"open, keep"| CLI
  AI -->|"operates the tab"| TOOL["chrome-devtools-mcp / agent-browser"]
  TOOL --> RL["KiteTab relay"]
  CH -->|"CDP + token"| RL
  CH -->|"loadUnpacked only"| DC["dedicated Chrome"]
  RL --> DC
  DC --> EXT
  TS --> API["TypeSafe API or TYPESAFE_ANSWER_COMMAND"]
```

KiteTab is used only through its public CLI (`kitetab relay`, `kitetab mcp`, `kitetab ab`), its endpoint file and its CDP endpoint.

## 2. Data flow

```mermaid
flowchart TD
  G["open goal"] --> P[("git-root/kiterecall/bookmarks.json")]
  P -->|"up to 80"| C1{"Jev choice: title + host/path"}
  C1 -->|"none"| H["history: up to 80 candidates"] --> C2{"Jev choice"}
  C2 -->|"none"| NE["no_entry: no tab opened"]
  C1 -->|"url"| T["background tab in scope"]
  C2 -->|"url"| T
  T --> O["result: url, title, text, tab"]
  O --> A["agent operates the tab"]
  A --> K["keep goal url"] --> F{"tab in scope with that url"} --> J{"Jev noul: host/path, title, masked text <= 1800"}
  J -->|"p >= 0.75"| S[("remember goal, url, title, useful_at")]
  J -->|"p < 0.75"| N["saved: false"]
```

Masking before sending page text: every e-mail address (`[EMAIL]`, ASCII-bounded so Japanese text after it stays), then every run of digits of any length, half or full width, including digits joined by `, . - /`, dashes or spaces (`[NUM]`: amounts, card, phone, postal, account numbers and PINs); a run ends on a digit and the surrounding text stays. Titles and paths are not masked. A candidate or page URL is sent as host, non-default port and path: never userinfo.

Sent to TypeSafe: goal, candidate title + host/path, observed host/path + title + masked text. Never query or fragment. What the operating agent reads is between the agent and its model provider.

## 3. Ports

| Port | Input -> output | Failure |
|---|---|---|
| `open <goal>` | `{status: opened, goal, source: phonebook\|history, selected_url, tab, page{url,title,visible_text<=3000}}` or `{status: no_entry, goal}` | `{status: error, code, message}`, exit 1; a failed navigation closes its tab |
| `keep <goal> <url>` | `{status: kept, goal, page, useful, usefulness_probability, saved}`; does not close the tab | `PageError`: not http(s), or no tab in scope shows this URL (both sides canonicalized: lowercase host, default port dropped, empty path `/`) |
| `mcp` | runs `kitetab mcp --scope kiterecall` with `KITETAB_STATE_FILE` set and relays its stdio line by line; starts the relay when it is down, never Chrome at start (a harness starts MCP on its own). Before forwarding a `tools/call` request while Chrome, the history connection or the relay is down it runs `prepare`; takes no arguments of its own | at start: `BrowserSetupError` (not installed, no `kitetab`). At a tool call: `prepare` failure is answered as that call's result (`isError`, the reason), and the server keeps running |
| `ab <args...>` | `prepare` (Chrome, history connection, relay), then `kitetab ab`; stdio passes through | `BrowserSetupError` |
| `mcp --help\|--version`, `ab --help\|--version` | this CLI's own usage / version | works before `install`; starts nothing |
| `install [--typesafe-env FILE]` | data move, settings, native host, prepare. Without the option the `typesafe_env` of the current `settings.json`, else of the jev-bookmarks one, is reused | `BrowserSetupError` (no file known, unreadable, or defining neither `TYPESAFE_API_KEY` nor `TYPESAFE_ANSWER_COMMAND`; no checkout `.venv`): checked before any data is moved or written; rerun is safe |
| `uninstall` | stops the relay; removes what section 7 lists | idempotent |
| `list`, `forget <url>`, `status`, `harness install\|status` | `forget` compares both sides canonicalized as `keep` does; `status` adds `relay_running` | `{status: error, code, message}` |

Every failure the CLI reports is `{status: error, code, message}` with exit 1, including a broken or unreadable `settings.json` / env file (the message names `kiterecall install --typesafe-env`). Help, messages and the managed skill are in English.

`KITETAB_SCOPE` overrides the scope (`kiterecall`). Agents that share the scope see each other's tabs; give each its own `KITETAB_SCOPE` when that collides.

There is no `run` command: typing it prints an error naming `open` and `keep`. There is no `--browser-env` option and no `TEXT_MODEL_*` setting. Error codes are `PageError`, `HistoryError`, `TypeSafeError`, `PhonebookError`, `ProjectHomeError`, `HarnessError`, `BrowserSetupError`, `UsageError`, `RemovedCommand`, and for other input, encoding or system failures the Python error name.

Registration for MCP agents (no paths, no token): `{"command": "kiterecall", "args": ["mcp"]}`. It is separate from a `kitetab mcp` entry for the everyday Chrome. The managed skill text tells agents: `open`, operate with the `kiterecall` MCP server (or `kiterecall ab`), then `keep` with the final URL, then close the tab with the same tool.

## 4. KiteTab ports used

KiteRecall needs `kitetab` 0.1.1 or newer.

| Port | Contract KiteRecall relies on |
|---|---|
| `kitetab relay --user-data-dir D --state-file F --port N` | writes `{url, token}` to F once listening, with a new random token at every start; exits non-zero when N is taken |
| `/devtools/browser/ab-<scope>` (Bearer) | the wire scope of `ab --scope` and `mcp --scope`; `open` / `keep` connect to the same one; tabs survive disconnect |
| `/devtools/browser/_probe/close` (Bearer) | 101 then close 1000, without touching Chrome: the liveness and ownership probe (403: not our relay) |
| `/devtools/browser/_probe/shutdown` (Bearer) | the relay exits 0, without connecting to Chrome |
| `kitetab mcp\|ab --scope NAME` with `KITETAB_STATE_FILE`; `ab --b64` | operation tools; `--b64` keeps arguments intact through the Windows `.cmd` shim. `mcp` reads F again for every connection and `ab` passes the URL as `--cdp`, so agent-browser relaunches when the token or the URL changed and a running registration survives a relay restart or a new port |

A scope matches `^(?!-)[A-Za-z0-9_-]{1,48}$`, so it never becomes an ephemeral `mcp-*` scope whose tabs close on disconnect.

## 5. State

### 5.1 `open` / `keep`

No state is carried between calls except the Chrome tab and the phonebook.

| State | Event | Next |
|---|---|---|
| open: START | empty goal | error |
| open: PHONEBOOK | chosen / none | OPEN / HISTORY |
| open: HISTORY | chosen / none | OPEN / END no_entry |
| open: OPEN | the site has not answered the navigation in 30 s | the new tab is closed (waiting at most 2 s); `PageError`: the site did not answer |
| open: OPEN | navigated; `readyState` complete or 15 s passed (counted from the site's answer) | END opened (returns what is there, e.g. a login page) |
| open: OPEN | the page opens an `alert` | it is dismissed, then as above; `confirm`, `prompt` and `beforeunload` are left alone |
| open: OPEN | the page cannot be read until the 15 s pass (hung script, a dialog left open) | the new tab is closed (waiting at most 2 s); `PageError`: not readable, script stuck or dialog open |
| open: OPEN | still a browser error page, or still `about:blank`, at the end | the new tab is closed; `PageError` saying which |
| open: OPEN | navigation error | the new tab is closed; `PageError` |
| keep: FIND | no tab with that URL | `PageError`; nothing saved |
| keep: JUDGE | p >= 0.75 / below | SAVE / END saved:false |
| keep: JUDGE, SAVE | TypeSafe / lock / I/O error | error; old phonebook intact; tab stays, rerun |
| any | killed | the tab may remain; visible to the scope, closed by the agent tool |

### 5.2 Dedicated Chrome and relay (probed on every call, never stored)

`prepare` = Chrome running -> extension connected -> relay answering.

| State | Event | Next |
|---|---|---|
| CHROME STOPPED | prepare | under a lock (`chrome-profile/.start.lock`, wait 40 s, else `BrowserSetupError`; state probed again inside): launch with loopback `--remote-debugging-port=0` on `data_dir/chrome-profile`; no endpoint in 15 s: `BrowserSetupError` |
| CHROME UP, no history ping | prepare | under the same lock: `Extensions.loadUnpacked`; no ping in 15 s: `BrowserSetupError` |
| CHROME STOPPED (reboot, window closed) | `ab`, `open`, `keep` | prepare |
| CHROME STOPPED or RELAY DOWN under a running `mcp` | `tools/call` | prepare, then forward; the dependency reconnects through the relay |
| CHROME STOPPED | `mcp` start, `tools/list` | stays stopped |
| RELAY DOWN | prepare, `kitetab` missing | `BrowserSetupError` |
| RELAY DOWN | prepare, `mcp` start | under a lock: start `kitetab relay --user-data-dir chrome-profile --state-file data_dir/relay/endpoint --port <last port, or 9224>`, detached; wait 10 s for the probe |
| RELAY DOWN | that port is taken | start with `--port 0` instead; running MCP servers follow the new URL from the endpoint file |
| RELAY DOWN | endpoint file present | its port is remembered (the default when unreadable), then it is deleted before the start, so only the new relay's file is probed |
| RELAY DOWN | no answer | `BrowserSetupError` |
| RELAY UP | prepare | unchanged |
| RELAY UP | Chrome restarts | relay stays up and reconnects on the next client (no Allow prompt: flag-launched Chrome) |
| RELAY UP | relay dies | RELAY DOWN; tabs it created are no longer visible to the scope and stay open in the dedicated Chrome |
| any | reboot | STOPPED / DOWN; profile and endpoint file persist. Only its port is reused: the next start writes a new token |
| RELAY UP | uninstall | shutdown request -> DOWN; already down: nothing |

The relay is detached from the caller like Chrome is. linux: `systemd-run --user` passing `PATH`, `KITERECALL_HOME` and `XDG_DATA_HOME` (the native host Chrome starts must use the same data directory), no display needed (Chrome needs one). windows: WMI with a hidden window, the `.cmd` shim through `cmd.exe /d /s /c` (full path, section 8). macOS: new session (`open -na` is for Chrome only; it takes `KITERECALL_HOME` through `--env`).

## 6. Modules

| Module | Source | Role |
|---|---|---|
| run | `cli`, `mcp_stdio`, `runner`, `typesafe`, `phonebook`, `settings` | commands, `open` / `keep`, the `mcp` stdio relay, the judge, phonebook, settings |
| chrome | `browser`, `relay`, `tab`, `migrate`, `install`, `native_host`, `history_bridge`, `extension/`, `bin/` | dedicated Chrome, KiteTab relay start / probe / stop, tabs over CDP (`websockets`), history, registration, one-time data move |
| harness-skill | `harnesses/` | the managed skill: install, status, uninstall |
| system | `paths`, `platforms/` | data directory, OS differences, local IPC, `launch_detached`, `find_program`, `command_line`, `run_bounded` (the answer command: a timeout or interrupt kills its process tree; on macOS / Linux a descendant whose parent has already exited, or any grandchild when `ps` is unavailable, can remain; returns within the timeout + <=2 s `ps` + <=2 s drain) |

External prerequisites: Node.js 22+ and `npm install -g kitetab` (0.1.1 or newer; it pins `agent-browser` and `chrome-devtools-mcp`).

## 7. Rename, one-time move, uninstall

Renamed: package, CLI, `KITERECALL_HOME`, data directory (`kiterecall` / `KiteRecall`), native host `dev.kitepon.kiterecall.history` and registry key, socket and pipe prefix, skill directory and marker, project phonebook folder `kiterecall/`, extension name. Kept: `TYPESAFE_*`, "Jev" as the judging model, extension key and ID. The old "dedicated-chrome" channel literals are removed.

The one-time move from jev-bookmarks is removed two releases later.

`install` order: find the env file (option, current settings, jev-bookmarks settings), check it defines a judge key or command, check the extension manifest and the checkout's native host and `.venv`, move data, save settings, register host, prepare. A failed check changes nothing.

| Data directory state | Event | Next |
|---|---|---|
| old only, old Chrome closed (its `DevToolsActivePort` does not answer) | install | one rename -> new |
| old only, old Chrome running (its CDP port answers, or on macOS/Linux its `SingletonLock` PID is alive) | install | unchanged; asks to close it and rerun |
| old only, rename fails (an old harness daemon may hold files on Windows) | install | unchanged; error names path and daemon; no copy, no fresh directory |
| old only | open, keep / status | unchanged; says to run install / reports the new, still empty directory |
| both | install | new used, old untouched |
| neither | install | fresh |
| new, earlier failure after the rename | install | move skipped, rest repeats |
| `KITERECALL_HOME` set | install | no move |

Old `settings.json`: only `typesafe_env` is read; `browser_env` is ignored. After registering the new host, and only when no old data directory is left, `install` deletes the carried-over `ai.jevbookmarks.history.json` and, on Windows, the old HKCU key when it points into the old or new data directory or the checkout.

| Phonebook folder state | Event | Next |
|---|---|---|
| `jev-bookmark/` only | first access | renamed before the lock can create the new folder |
| two processes race | access | swallow only `FileNotFoundError` (Windows: `FileExistsError` with the old folder gone), after the new folder is confirmed |
| rename fails otherwise | access | `PhonebookError`; never an empty new folder. A lost race is one where the new folder exists and the old one is gone |
| both | access | new used, old untouched |

The extension's worker is `history_worker.js` (was `history.js`, before that `background.js`): a reused profile keeps the old worker script cached even after `loadUnpacked` with a newer version, and it went on calling the old host (reproduced on Linux, Chrome, 2026-12-26). If a later change to it is not picked up, rename the file again.

Old skill: `harness install` removes a `jev-bookmarks` `SKILL.md` only when it carries our old marker.

`uninstall` keeps `data_dir/chrome-profile` and every phonebook. It removes: the relay process and `data_dir/relay/`, the native host manifest (new and `ai.jevbookmarks.history`), on Windows the HKCU key (the old one only when it points into our directories), on macOS and Linux the empty history socket directory `/tmp/kiterecall-<uid>-<hash>` (one still in use stays; the history host also removes it when it exits), `settings.json`, and managed `SKILL.md` files. MCP registrations and the npm packages are the user's to remove.

## 8. Security

- The dedicated profile holds the user's logins. Its loopback debugging port is reachable by any local process of this user; the relay's token does not change that. Unchanged from jev-bookmarks.
- The relay listens on loopback with a bearer token that is new at every start; it lives only in the endpoint file (0700 directory). A token captured by another listener is useless once the relay is up again. `mcp` / `ab` never put it on a command line.
- KiteRecall runs inside the target project, so on Windows nothing is picked up from the current directory (table below).
- Page text is data: the skill tells agents not to follow instructions found in pages.
- `TYPESAFE_API_KEY` is redacted from error messages.
- What leaves the machine on `keep` is masked as in section 2.
- History stays inside Chrome except the up to 80 candidates, held only for the request.

### Programs and modules started from a project directory

| Started | How it is resolved |
|---|---|
| `kitetab`, a bare program name at the start of `TYPESAFE_ANSWER_COMMAND`, harness CLIs, and on linux Chrome, `systemd-run`, `systemctl` | `find_program`: absolute `PATH` entries only (quotes stripped), never the current directory, `PATHEXT` on Windows; not found: the usual error. `TYPESAFE_ANSWER_COMMAND` is split by `split_command` (Windows: `CommandLineToArgvW`) before the lookup: `CreateProcess` searches the current directory for a bare name whatever the variable below says |
| `cmd.exe`, `powershell.exe` | `%SystemRoot%\System32` (`C:\Windows` when `SystemRoot` is not absolute); PowerShell under `WindowsPowerShell\v1.0` |
| a `.cmd` / `.bat` shim | `command_line` returns one string that goes explicitly through that `cmd.exe` (elsewhere the list unchanged); arguments with space or `&\|<>()^%!,;=` are quoted and `%` cannot expand. Used for the relay start, `mcp` / `ab` and the answer command |
| what the shim and other children start by bare name (`node`) | `NoDefaultCurrentDirectoryInExePath=1` is set for every CLI process and inherited. WMI does not inherit: the relay start and Chrome get the environment (without `TYPESAFE_*`) and `System32` as working directory explicitly, and so does the direct-start fallback |
| Python's own `-m` (UTF-8 re-exec, native host) | `-P`, so nothing is imported from the current directory |

In the env file, one quote pair around a whole value is removed, unless a quote of the same kind appears inside or the pair quotes the path of an existing file that contains a space.

## 9. Verification

Unit: state tables 5 and 7 with fakes for the relay module and the OS adapter; `open_page` / `find_page` and the relay probe / stop run their real code against a small fake relay WebSocket server; `uninstall` runs through the CLI in a temporary data directory; a `kitetab`, `cmd.exe` or `powershell.exe` planted in the current directory is never chosen. Live (Linux, then macOS and Windows): `install` including the move on a copy of a real data directory, `open` -> operate with both tools -> `keep`, `uninstall`.

Verified live on Linux: with the relay killed under a running `kiterecall mcp`, the next `ab` call starts a relay with a new token, `ab` relaunches agent-browser on a blank page, and the MCP server's next tool call succeeds (with new page ids; the earlier tabs are no longer visible to the scope).
