# KiteRecall

[![CI](https://github.com/kitepon/kiterecall/actions/workflows/ci.yml/badge.svg)](https://github.com/kitepon/kiterecall/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> 行ったことのあるページを覚えておき、AIエージェントをそこへ連れ戻すCLIです。

**日本語** · [English](README.en.md) · [設計](docs/design.md)

KiteRecallは、Gitプロジェクトの電話帳か専用Chromeの閲覧履歴から目的に合う入口ページを選び、背面のタブで開きます。ページの操作は呼び出したAIが行い、最後にもう一度呼ぶと、役立ったページを電話帳に残します。macOS・Windows・Linux向けで、Claude Code・Codex・Cursor・Grok Buildから呼べます。

**プレビュー版です。** 旧 `jev-bookmarks` の後継です。

## 使い方

対象のGitプロジェクトの中で実行します。

```sh
kiterecall open 'Example Domainのページを表示する'
# → {"status": "opened", "source": "history", "tab": "...", "page": {"url": "https://example.com/", ...}}

# 開いたタブを操作する（MCPの kiterecall サーバーか、agent-browser）
kiterecall ab snapshot

kiterecall keep 'Example Domainのページを表示する' 'https://example.com/'
# → {"status": "kept", "useful": true, "saved": true, ...}
```

```mermaid
flowchart LR
    A["目的文"] --> B["プロジェクトの電話帳"]
    B -->|"候補がない"| C["専用Chromeの履歴"]
    B --> D["Jevが入口URLを選ぶ"]
    C --> D
    D --> E["背面のタブで開く"]
    E --> F["呼び出したAIが操作"]
    F --> G{"keep: Jevが役立つと判定？"}
    G -->|"はい"| H["電話帳に記録"]
    G -->|"いいえ"| I["記録しない"]
```

| コマンド | 内容 |
| --- | --- |
| `open '<目的>'` | 入口を選んで背面のタブで開く。合うページが無ければ `no_entry`（タブは開かない） |
| `keep '<目的>' '<URL>'` | そのURLを表示しているタブを読み、役立てば記録する。タブは閉じない |
| `mcp` | 開いたタブ向けのMCPサーバー（`chrome-devtools-mcp`）を動かす。専用Chromeは最初の道具の呼び出しで起動する |
| `ab <引数...>` | `agent-browser` のコマンドを実行する。必要なら専用Chromeを起動する |
| `install [--typesafe-env <ファイル>]` | この端末を設定する。省略すると、今か jev-bookmarks の設定が指す環境ファイルを使う |
| `uninstall` | 中継・登録・設定・スキルを消す。専用プロファイルと電話帳は残る |
| `harness install [harness...]` | `claude`・`codex`・`cursor`・`grok` にスキルを入れる（省略時は検出できた全部） |
| `harness status` | 各ハーネスのスキルの状態を表示する |
| `status` | 専用Chrome・履歴接続・中継の状態を表示する |
| `list` | 電話帳を見る |
| `forget <URL>` | 電話帳からURLを消す |

## 導入

Python 3.12以上、`uv`、Git、Google Chrome、Node.js 22以上、[KiteTab](https://github.com/kitepon/kitetab) 0.1.1以上、[TypeSafe](https://docs.typesafe.ai/)のAPIキーが必要です。

```sh
npm install -g kitetab
git clone https://github.com/kitepon/kiterecall.git
cd kiterecall
uv sync --locked
uv tool install --editable .
kiterecall install --typesafe-env /path/to/typesafe.env
kiterecall harness install
```

`typesafe.env` には `TYPESAFE_API_KEY` を書きます。キーを端末に置きたくない時は、代わりに `TYPESAFE_ANSWER_COMMAND` へコマンドを書くと、要求JSONを標準入力で渡し、TypeSafeの応答JSONを標準出力から受け取ります（両方あるときはコマンドを優先します）。このファイルはリポジトリに置かないでください。チェックアウトは拡張の読み込み元なので、そのまま残してください。

`install` はNative Messaging hostを登録し、Google ChromeをKiteRecall専用のプロファイルで起動して、履歴拡張（権限は `history` と `nativeMessaging`）を読み込み、[KiteTab](https://github.com/kitepon/kitetab)の中継を起動します。専用Chromeは普段のChromeと履歴・ログイン状態を共有しないので、必要なサイトはこのウィンドウでログインしてください。

MCPを使うエージェントには、次の登録を足します。普段のChrome向けの `kitetab mcp` とは別の登録です。

```json
{"command": "kiterecall", "args": ["mcp"]}
```

同じスコープ（既定 `kiterecall`）を使うエージェントは、互いのタブが見えます。分けたい時は `KITETAB_SCOPE` を指定してください。

### jev-bookmarks からの移行

以前の専用Chromeを閉じてから `kiterecall install` を実行すると、専用プロファイル（ログインと履歴）を引き継ぎます。プロジェクトの `jev-bookmark/` は、最初に使った時に `kiterecall/` へ移します。古いCLIは `uv tool uninstall jev-bookmarks` で消してください。`run` コマンドと `--browser-env` はなくなりました。

## 保存と外部送信

- 電話帳は `<プロジェクトルート>/kiterecall/bookmarks.json` です。生成する `.gitignore` が中身をGitの対象から外します。目的文、URL（クエリを含む）、タイトル、時刻が残ります。
- TypeSafeへ送るのは、目的文、最大80件の候補のタイトルとホスト名・パス、`keep` の時のホスト名・パス・タイトル・表示文の先頭（最大1800文字）です。表示文ではメールアドレスとすべての数字の並びを伏せます。タイトルとパスはそのまま送ります。URLのクエリとフラグメントは送りません。
- ページを操作するAIが読む内容は、そのAIとモデル提供者の間の扱いになります。

## 開発

開発への参加は[CONTRIBUTING.md](CONTRIBUTING.md)、脆弱性の報告は[SECURITY.md](SECURITY.md)、変更の内容は[CHANGELOG.md](CHANGELOG.md)を参照してください。ライセンスは[MIT License](LICENSE)です。KiteRecallは[kitepon.dev](https://kitepon.dev/)が開発しています。
