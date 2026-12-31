# KiteRecall: target design

KiteRecall remembers where you have been and takes an agent back there. It picks an entry page from a project phonebook or from the history of the Chrome the user already uses, opens it in a background tab, and, in a second call, saves the page the agent ended on if Jev judges it useful.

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
    R --> CH["chrome: relay / tab / history"]
    CLI --> HS["harness-skill"]
    CH --> SY["system: OS adapter"]
  end
  AI -->|"open, keep"| CLI
  AI -->|"operates the tab"| TOOL["chrome-devtools-mcp / agent-browser"]
  TOOL --> RL["shared KiteTab relay or extension host"]
  CH -->|"CDP + token, proofKey proof"| RL
  RL --> C["everyday Chrome"]
  CH -->|"copy, never write"| H[("profile History")]
  TS --> API["TypeSafe API or TYPESAFE_ANSWER_COMMAND"]
```

KiteTab is used only through its public CLI (`kitetab relay`, `kitetab mcp`, `kitetab ab`), its endpoint file and its CDP endpoint. KiteRecall ships no extension, Native Messaging host or second Chrome: with KiteTab 1.0 the endpoint is KiteTab's own extension host (endpoint file with `mode: "extension"`), which serves the same proof, probe and CDP paths as the relay.

## 2. Data flow

```mermaid
flowchart TD
  G["open goal"] --> P[("data_dir/phonebooks/hash of git root/bookmarks.json")]
  P -->|"up to 80"| C1{"Jev choice: title + host/path"}
  C1 -->|"none"| H["history snapshot: up to 80 ranked candidates"] --> C2{"Jev choice"}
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

An e-mail address is a local part followed by `@` or `＠` and a domain with a dot, or `localhost`; a local part changes between ASCII and other letters only across `. _ % + -` (`アリス.suzuki` is one, `連絡先user` is `user`). Saved titles are cut to 500 characters.

Sent to TypeSafe: goal, candidate title + host/path, observed host/path + title + masked text. Never query or fragment. What the operating agent reads is between the agent and its model provider.

## 3. Ports

| Port | Input -> output | Failure |
|---|---|---|
| `open <goal>` | `{status: opened, goal, source: phonebook\|history, selected_url, tab, page{url,title,visible_text<=3000}}` or `{status: no_entry, goal}` | `{status: error, code, message}`, exit 1; a failed navigation closes its tab. The phonebook is asked first, so a hit needs no history; the relay is ensured only before a tab is opened or read |
| `keep <goal> <url>` | `{status: kept, goal, page, useful, usefulness_probability, saved}`; does not close the tab | `PageError`: not http(s), or no tab in scope shows this URL (both sides canonicalized: lowercase host, default port dropped, empty path `/`) |
| `mcp` | ensures the shared relay, then runs `kitetab mcp --scope kiterecall` with `KITETAB_STATE_FILE` set (never `TYPESAFE_*`) and relays its stdio line by line. Before forwarding a `tools/call` request while the relay is down it starts it; takes no arguments of its own | at start: `BrowserSetupError` (not installed, no `kitetab`, relay). At a tool call: the failure is answered as that call's result (`isError`, the reason), and the server keeps running |
| `ab <args...>` | ensures the relay, then `kitetab ab`; stdio passes through | `BrowserSetupError` |
| `mcp --help\|--version`, `ab --help\|--version` | this CLI's own usage / version | works before `install`; starts nothing |
| `install [--typesafe-env FILE]` | `{status: installed, settings, browser}`; saves the env file path, makes the file `0600` when it is the caller's own regular file, removes an older private relay. Without the option the `typesafe_env` of the current `settings.json`, else of the jev-bookmarks one, is reused | `BrowserSetupError` (no file known, unreadable, or defining neither `TYPESAFE_API_KEY` nor `TYPESAFE_ANSWER_COMMAND`): nothing is written; rerun is safe |
| `uninstall` | `{status: uninstalled, removed_skills, kept}`; section 7 | idempotent |
| `status` | `{browser: {chrome_user_data_dir, profile, history_readable, remote_debugging_enabled, relay_state_file, relay_running}, harnesses, phonebooks}` (`phonebooks` = the folder holding every project phonebook); `remote_debugging_enabled` = `DevToolsActivePort` is a file; `chrome_user_data_dir` is this call's directory, not necessarily the running relay's | `BrowserSetupError` for a relative `KITETAB_*` path |
| `list`, `forget <url>`, `harness install\|status` | `forget` compares both sides canonicalized as `keep` does | `{status: error, code, message}` |

Every failure the CLI reports is `{status: error, code, message}` with exit 1, including a broken or unreadable `settings.json` / env file (the message names `kiterecall install --typesafe-env`). Help, messages and the managed skill are in English.

`KITETAB_SCOPE` overrides the scope (`kiterecall`). Agents that share the scope see each other's tabs; give each its own `KITETAB_SCOPE` when that collides.

There is no `run` command: typing it prints an error naming `open` and `keep`. There is no `--browser-env` option and no `TEXT_MODEL_*` setting. Error codes are `PageError`, `HistoryError`, `TypeSafeError`, `PhonebookError`, `ProjectHomeError`, `HarnessError`, `BrowserSetupError`, `UsageError`, `RemovedCommand`, and for other input, encoding or system failures the Python error name.

Registration for MCP agents (no paths, no token): `{"command": "kiterecall", "args": ["mcp"]}`. It is separate from a `kitetab mcp` entry: both drive the same Chrome, each in its own scope. The managed skill text tells agents: `open`, operate with the `kiterecall` MCP server (or `kiterecall ab`), then `keep` with the final URL, then close the tab with the same tool.

## 4. KiteTab ports used

KiteRecall needs `kitetab` 0.1.3 or newer (the endpoint file carries `version`). The relay is shared with every other KiteTab client of this user.

| Port | Contract KiteRecall relies on |
|---|---|
| `kitetab relay --user-data-dir D --state-file F --port N` | writes `{url, token, proofKey}` to F once listening, both secrets new at every start; exits non-zero when N is taken |
| upgrade header `X-KiteTab-Nonce` -> `X-KiteTab-Proof` | lowercase hex HMAC-SHA256 of the nonce under the 32 bytes of `proofKey`; KiteRecall sends 32 hex characters and drops the connection at once without the right proof |
| `/devtools/browser/ab-<scope>` (Bearer) | the wire scope of `ab --scope` and `mcp --scope`; `open` / `keep` connect to the same one; tabs survive disconnect |
| `/devtools/browser/_probe/close` (Bearer) | 101 then close 1000, without touching Chrome: the liveness and ownership probe |
| `/devtools/browser/_probe/shutdown` (Bearer) | the relay exits 0; used only on an older relay (no `proofKey`, no `version`, or older than 0.1.3) and on the private relay of an older KiteRecall |
| `kitetab --version` | prints `X.Y.Z`, exit 0 (a CLI too old to know it exits 64); asked within 5 s, without `TYPESAFE_*`, when nothing answers, before anything is stopped, deleted or started. 1.0.0 or newer: KiteRecall starts no relay |
| endpoint file `mode: "extension"` | written by the extension host of KiteTab 1.0, removed by it on exit. KiteRecall never deletes or rewrites such a file and never sends that host `/shutdown` |
| `kitetab mcp\|ab --scope NAME` with `KITETAB_STATE_FILE`; `ab --b64` | operation tools; `--b64` keeps arguments intact through the Windows `.cmd` shim. They read F again, so a running registration survives a relay restart. They do not verify the proof themselves |

The endpoint file is `KITETAB_STATE_FILE` (`~` expanded, must be absolute), else `~/.config/kitetab/endpoint`. A scope matches `^(?!-)[A-Za-z0-9_-]{1,48}$`, so it never becomes an ephemeral `mcp-*` scope whose tabs close on disconnect.

## 5. State

### 5.1 `open` / `keep`

No state is carried between calls except the Chrome tab and the phonebook.

The phonebook of a project is `data_dir()/phonebooks/<sha256 hex of normcase(git root)>/bookmarks.json` (folders `0700`, file `0600`). Nothing in the project's worktree is read or written, so a cloned repository cannot supply entries; moving the project starts an empty phonebook.

| State | Event | Next |
|---|---|---|
| `data_dir`, `phonebooks`, the project folder, `bookmarks.json` or its lock file is a symlink or junction (dangling included), or not a folder / regular file respectively | read, keep, forget | `PhonebookError` before anything is followed, created or changed; removing that entry recovers |
| absent | read | empty |
| absent | keep, forget | folders created, then locked read-modify-write |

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
| keep: FIND | the page does not answer reading in 30 s while Chrome itself still answers (script stuck or dialog open) | `PageError`: did not answer within 30 s (script stuck or dialog open), close any dialog and rerun, or close its tab and open the page again with KiteRecall; nothing saved |
| keep: FIND | Chrome answers the read with an error, or with an unreadable result (exception or unexpected value) | `PageError`: may still be loading, wait or reload the tab and rerun (never claims a stuck script or 30 s wait); nothing saved |
| keep: JUDGE | p >= 0.75 / below | SAVE / END saved:false |
| keep: JUDGE, SAVE | TypeSafe / lock / I/O error | error; old phonebook intact; tab stays, rerun |
| open: OPEN, keep: FIND | Chrome cannot be reached before any reply: the relay closes with a reason | `PageError`: the cause and the next step when known (open Chrome, turn on chrome://inspect/#remote-debugging, click Allow, macOS Privacy & Security), else the relay's reason with check-Chrome-and-rerun; on an extension host (`mode: "extension"`) only check Chrome and the KiteTab extension, then rerun; nothing saved |
| open: OPEN, keep: FIND | Chrome sends no reply before the timeout | `PageError`: Chrome did not answer (click Allow if shown, or restart Chrome, then rerun); nothing saved |
| open: OPEN, keep: FIND | after a reply from Chrome, the connection is lost (the relay closes for any reason, or answers `upstream closed`), or a command other than `open`'s navigation and page reading and `keep`'s page reading gets no answer in 30 s (after a `keep` read without an answer, this is the detach) | `PageError`: the connection was lost or Chrome stopped answering; check that Chrome is open and run again (never the Allow prompt); nothing saved. `open` tries to close its new tab (at most 2 s); if Chrome is still running, the tab may remain |
| any | killed | the tab may remain; visible to the scope, closed by the agent tool |

### 5.2 Shared relay (probed on every call, never stored)

| State | Event | Next |
|---|---|---|
| UP (the probe is answered with the right proof) | ensure | unchanged; the relay keeps the Chrome user data directory it was started with. When this call's directory (5.3) differs, history is read from this call's and tabs open in the relay's, without an error, until the relay is replaced: the `kitetab relay` process ends (or a reboot) and the next KiteRecall command starts it with that command's value; a KiteTab service is installed again with the new value |
| DOWN, `kitetab` missing | ensure | `BrowserSetupError` |
| DOWN, the file says `mode: "extension"`, or `kitetab --version` is 1.0.0 or newer | ensure | `BrowserSetupError`: open Chrome with the KiteTab extension (first time: `npx kitetab setup`), naming the endpoint file. Nothing is stopped, deleted or started; the next call after the host is up succeeds |
| DOWN (no file, no answer, wrong or missing proof), `kitetab` 0.x | ensure | under a lock next to the endpoint file (30 s), probed again inside: `kitetab --version` (next row); for a file with `url` + `token` but no `proofKey`, or with no `version` or one older than 0.1.3, a best-effort shutdown; the file is deleted; `kitetab relay` starts detached on 9223, or on 0 when 9223 is taken |
| DOWN, `kitetab` unusable | `kitetab --version` is older than 0.1.3 or exits 64; or it fails, takes over 5 s or prints no version | `BrowserSetupError` naming the upgrade, or `Cannot start the KiteTab relay`; the older relay and its file are untouched, so upgrading `kitetab` and rerunning recovers |
| STARTING | the new file has no `proofKey`, no `version`, or one older than 0.1.3 (`kitetab` older than 0.1.3) | best-effort shutdown, file deleted, `BrowserSetupError` naming the upgrade |
| STARTING | no proven answer in 10 s | `BrowserSetupError` with the command to run by hand |
| UP | Chrome restarts, or remote debugging is off | the relay stays up; the next client connects again. Chrome may ask the user to **Allow** |
| UP (extension host) | Chrome quits or the extension stops | the host exits and removes its file: DOWN, extension rows above |
| UP | `install` / `uninstall` | unchanged: the shared relay is never stopped |
| UP, restarted after the tab was opened | keep | the old tab stays open in Chrome but belongs to no scope (the operation tools do not see it either): `PageError` (no tab shows this URL), nothing saved; open the URL again in this scope |
| any | reboot | DOWN; the next command starts it with new secrets |

The relay is detached from the caller and gets no `TYPESAFE_*`. linux: `systemd-run --user` passing `PATH`, `KITERECALL_HOME`, `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, `KITETAB_CHROME_DIR`, `KITETAB_STATE_FILE`, else a new session. windows: WMI with a hidden window, the `.cmd` shim through `cmd.exe /d /s /c` (full path, section 8). macOS: new session.

### 5.3 History (read on demand, nothing kept)

Chrome user data directory: `KITETAB_CHROME_DIR` (`~` expanded, must be absolute), else linux `${XDG_CONFIG_HOME:-~/.config}/google-chrome` (`XDG_CONFIG_HOME` only when absolute), `chromium` when that does not exist; macOS `~/Library/Application Support/Google/Chrome`; windows `%LOCALAPPDATA%\Google\Chrome\User Data`.

One profile, in this order: `KITERECALL_CHROME_PROFILE`; `Local State` `profile.last_used`; the first of `profile.last_active_profiles`; `Default`; the first of `profile.info_cache`, then of `Profile *`. Each needs a `History` file and a plain folder name (1-128 characters, no `/ \ :` or NUL, not `.`, `..`, `System Profile`, `Guest Profile`).

| State | Event | Next |
|---|---|---|
| search | invalid `KITETAB_CHROME_DIR` / `KITERECALL_CHROME_PROFILE`, or no user data directory | `HistoryError` naming the variable |
| search | no `History` yet, or no http(s) row | `[]` -> `no_entry` |
| SNAPSHOT | profile folder and files are not a real folder / real files (symlinks included) | `HistoryError` |
| SNAPSHOT | otherwise | copy `History`, `-wal`, `-journal` (never `-shm`) into a new `0700` temporary folder (windows: shared-mode `CreateFileW`) |
| QUERY | copy opened read-write (a hot journal is rolled back on the copy), `trusted_schema=OFF`, `query_only=ON` | rows: not hidden, http(s), newest 50000 |
| QUERY | database error, a file vanishing, windows sharing violation | once more after 50 ms, then `HistoryError` |
| QUERY | permission denied | `HistoryError` (names macOS Privacy & Security) |
| any | leaving the search | the temporary folder is deleted |
| SNAPSHOT, QUERY | killed (for example SIGTERM / SIGKILL) | the temporary folder can remain in the system temporary folder; the next time KiteRecall reads history (10 minutes or more later), it removes this user's own real `kiterecall-history-*` folders (never following symlinks; a failed cleanup does not stop the read) |

Ranking: one row per scheme, host with non-default port and path (newest kept); `matches * 20 + log1p(visits) * 2 + 4 / (1 + age_days / 30)`, newest first on a tie, top 80. Goal terms after NFKC + casefold: ASCII letters and digits, Katakana runs, Kanji runs (plus 2-character pairs of 3-8 character compounds), Hangul and other letter runs, each 2 characters or more.

## 6. Modules

| Module | Source | Role |
|---|---|---|
| run | `cli`, `mcp_stdio`, `runner`, `typesafe`, `phonebook`, `settings` | commands, `open` / `keep`, the `mcp` stdio relay, the judge, phonebook, settings |
| chrome | `relay`, `tab`, `history` | shared relay start / proof / probe, tabs over CDP (`websockets`), history snapshot and ranking |
| harness-skill | `harnesses/` | the managed skill: install, status, uninstall |
| system | `paths`, `platforms/` | data and Chrome directories, OS differences, `copy_sqlite_file`, `launch_detached`, `find_program`, `command_line`, `run_bounded` (the answer command and `kitetab --version`: a timeout or interrupt kills its process tree; on macOS / Linux a descendant whose parent has already exited, or any grandchild when `ps` is unavailable, can remain; returns within the timeout + <=2 s `ps` + <=2 s drain) |

External prerequisites: Node.js 22+ and `npm install -g kitetab` (0.1.3 or newer; it pins `agent-browser` and `chrome-devtools-mcp`).

## 7. Earlier versions and uninstall

Successor of `jev-bookmarks`. Kept for its users: `TYPESAFE_*`, the `typesafe_env` of its `settings.json` (read when KiteRecall has none), and two one-time cleanups removed two releases later. A phonebook inside a project (`<git-root>/kiterecall/` of 0.4.0, `jev-bookmark/`) is neither imported nor changed:

| State | Event | Next |
|---|---|---|
| managed `jev-bookmarks` skill | `harness install` / `uninstall` | removed only when it carries our old marker |
| `data_dir/relay/` (private relay of an earlier preview) | `install` / `uninstall` | best-effort shutdown of that relay, folder deleted |

The dedicated profiles of earlier versions (`chrome-profile` in the old or new data directory) are neither moved nor read nor deleted. On Windows an earlier `jev-bookmarks` install also leaves the registry key `HKCU\Software\Google\Chrome\NativeMessagingHosts\ai.jevbookmarks.history`. Only the extension in that dedicated Chrome used it; KiteRecall neither reads nor deletes it, and it can be deleted once `jev-bookmarks` is uninstalled.

`uninstall` removes `settings.json`, the private relay folder above and the managed `SKILL.md` files. It keeps Chrome, the shared relay, `~/.config/kitetab` and every phonebook (`data_dir()/phonebooks`). MCP registrations and the npm packages are the user's to remove.

## 8. Security

- KiteRecall works in the user's everyday Chrome: opened pages have the user's sign-ins, and history comes from real browsing.
- The relay listens on loopback with a token new at every start, kept only in the endpoint file (0700 directory). KiteRecall connects only to a relay that proves it holds `proofKey`, which is never sent; another listener on the port learns a token that is useless once the real relay is up again.
- The history is copied to a private temporary folder, read and deleted. If KiteRecall is force-killed while reading, the copy can remain there; KiteRecall removes it the next time it reads history, 10 minutes or more later. Nothing is written into the Chrome profile; symlinks are not followed.
- KiteRecall runs inside the target project, so on Windows nothing is picked up from the current directory (table below).
- The phonebook decides which page `open` opens with the user's sign-ins, so it lives in the user's own data folder, never in the project, and links there are not followed. A URL with control characters, or with a backslash or whitespace in its authority, is refused: parsers disagree on which host it names.
- Page text is data: the skill tells agents not to follow instructions found in pages.
- `TYPESAFE_API_KEY` is redacted from error messages before they are cut; the answer command line is not repeated in them.
- What leaves the machine on `open` and `keep` is described in section 2.

### Programs and modules started from a project directory

| Started | How it is resolved |
|---|---|
| `kitetab`, a bare program name at the start of `TYPESAFE_ANSWER_COMMAND`, harness CLIs, `ps`, and on linux `systemd-run`, `systemctl` | `find_program`: absolute `PATH` entries only (quotes stripped), never the current directory, `PATHEXT` on Windows; not found: the usual error. `TYPESAFE_ANSWER_COMMAND` is split by `split_command` (Windows: `CommandLineToArgvW`) before the lookup: `CreateProcess` searches the current directory for a bare name whatever the variable below says |
| `cmd.exe`, `powershell.exe` | `%SystemRoot%\System32` (`C:\Windows` when `SystemRoot` is not absolute); PowerShell under `WindowsPowerShell\v1.0` |
| a `.cmd` / `.bat` shim | `command_line` returns one string that goes explicitly through that `cmd.exe` (elsewhere the list unchanged); arguments with space or `&\|<>()^%!,;=` are quoted and `%` cannot expand. Used for the relay start, the `kitetab --version` check, `mcp` / `ab` and the answer command |
| what the shim and other children start by bare name (`node`) | `NoDefaultCurrentDirectoryInExePath=1` is set for every CLI process and inherited. WMI does not inherit: the relay start gets the environment (without `TYPESAFE_*`) and `System32` as working directory explicitly, and so does the direct-start fallback |
| Python's own `-m` (UTF-8 re-exec) | `-P`, so nothing is imported from the current directory |

In the env file, one quote pair around a whole value is removed, unless a quote of the same kind appears inside or the pair quotes the path of an existing file that contains a space.

## 9. Verification

Unit: the state tables of section 5 against a fake relay WebSocket server (proof, forged proof, old relay) and real SQLite files (WAL, hot journal, symlinks, profile choice); OS adapters with fakes; `install` / `uninstall` through the CLI in a temporary machine. Tests never touch the user's relay file or Chrome. Live (each OS): `install` -> `open` from history while that Chrome runs -> operate with both tools -> `keep` -> `uninstall`.
