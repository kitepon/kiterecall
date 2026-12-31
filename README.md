# KiteRecall

[![CI](https://github.com/kitepon/kiterecall/actions/workflows/ci.yml/badge.svg)](https://github.com/kitepon/kiterecall/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> 行ったことのあるページを覚えておき、AIエージェントをそこへ連れ戻すCLIです。

**日本語** · [English](README.en.md) · [設計](docs/design.md)

KiteRecallは、Gitプロジェクトの電話帳か普段使うChromeの閲覧履歴から目的に合う入口ページを選び、背面のタブで開きます。ページの操作は呼び出したAIが行い、最後にもう一度呼ぶと、役立ったページを電話帳に残します。macOS・Windows・Linux向けで、Claude Code・Codex・Cursor・Grok Buildから呼べます。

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
    B -->|"候補がない"| C["Chromeの履歴"]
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
| `mcp` | 開いたタブ向けのMCPサーバー（`chrome-devtools-mcp`）を動かす |
| `ab <引数...>` | `agent-browser` のコマンドを実行する。KiteTab 0.xでは、必要なら中継を起動する |
| `install [--typesafe-env <ファイル>]` | この端末を設定する。省略すると、今か jev-bookmarks の設定が指す環境ファイルを使う |
| `uninstall` | 設定とスキルを消す。Chrome、共有の中継、電話帳は残る |
| `harness install [harness...]` | `claude`・`codex`・`cursor`・`grok` にスキルを入れる（省略時は検出できた全部） |
| `harness status` | 各ハーネスのスキルの状態を表示する |
| `status` | Chromeの履歴と中継の状態を表示する |
| `list` | 電話帳を見る |
| `forget <URL>` | 電話帳からURLを消す |

## 導入

Python 3.12以上、`uv`、Git、Google Chrome、Node.js 22以上、[KiteTab](https://github.com/kitepon/kitetab) 0.1.3以上（1.0対応）、[TypeSafe](https://docs.typesafe.ai/)のAPIキーが必要です。

```sh
npm install -g kitetab@latest
git clone https://github.com/kitepon/kiterecall.git
cd kiterecall
uv export --locked --no-dev --no-emit-project -o dist/constraints.txt
uv tool install --editable . --constraints dist/constraints.txt
kiterecall install --typesafe-env /path/to/typesafe.env
kiterecall harness install
```

`typesafe.env` には `TYPESAFE_API_KEY` を書きます。キーを端末に置きたくない時は、代わりに `TYPESAFE_ANSWER_COMMAND` へコマンドを書くと、要求JSONを標準入力で渡し、TypeSafeの応答JSONを標準出力から受け取ります（両方あるときはコマンドを優先します）。このファイルはリポジトリに置かないでください。

KiteRecallは、普段使っているGoogle Chromeをそのまま使います。履歴もログイン状態もそのChromeのものです。つなぎ方は[KiteTab](https://github.com/kitepon/kitetab)の版で変わります。

- KiteTab 1.0以上: KiteTabの拡張機能でつなぎます。一度だけ `npx kitetab@latest setup` を実行し、KiteTabのポップアップで同意してください。KiteRecallは中継を起動しないので、拡張機能を入れたChromeを開いておきます。
- KiteTab 0.x: 一度だけ、Chromeで `chrome://inspect/#remote-debugging` を開いてリモートデバッグを有効にしてください。接続時にChromeが許可を求めたら「許可」を選びます。中継はKiteTabのもので、ほかのKiteTab利用者と共有し、必要な時にKiteRecallが起動します。

下の表の「中継」に関する説明は、KiteTab 0.xの場合です。

| 環境変数 | 意味 |
| --- | --- |
| `KITETAB_CHROME_DIR` | Chromeのユーザーデータの場所（絶対パス）。省略時はOS標準の場所。動いている共有の中継は、起動した時のChromeを使い続けます。値を変えたら、MCPの登録など `kiterecall` を起動するすべての所で同じ値にし、起動中の `kiterecall mcp` を開き直してから、`kitetab relay` のプロセスを終了するかPCを再起動してください（次のコマンドが新しい値で起動します）。KiteTabをサービスとして入れている時は、同じ値でKiteTabのインストーラーをもう一度実行します |
| `KITERECALL_CHROME_PROFILE` | 履歴を読むプロファイルのフォルダー名（例 `Profile 1`）。省略時は最後に使ったもの |
| `KITETAB_STATE_FILE` | 中継の接続先ファイル（絶対パス） |

MCPを使うエージェントには、次の登録を足します。`kitetab mcp` とは別の登録です。

```json
{"command": "kiterecall", "args": ["mcp"]}
```

同じスコープ（既定 `kiterecall`）を使うエージェントは、互いのタブが見えます。分けたい時は `KITETAB_SCOPE` を指定してください。

### jev-bookmarks からの移行

`kiterecall install` は、以前の設定が指す環境ファイルを引き継ぎます。プロジェクト内の `jev-bookmark/` は読み込みません。古いCLIは `uv tool uninstall jev-bookmarks` で消してください。以前の専用Chromeのプロファイルは使いません（削除もしません）。`run` コマンドと `--browser-env` はなくなりました。

## 保存と外部送信

- 電話帳はプロジェクトごとに、KiteRecallのデータの場所の `phonebooks/<プロジェクトの場所のハッシュ>/bookmarks.json` に置きます（場所は `kiterecall status` の `phonebooks`）。作業ツリーの中は読み書きしないので、クローンしたリポジトリに入っている電話帳は使いません。0.4.0以前の `<プロジェクトルート>/kiterecall/` も読み込まないので、`keep` で記録し直してください。プロジェクトを移動すると電話帳は空になります。目的文、URL（クエリを含む）、タイトル、時刻が残ります。
- 履歴は、Chromeの `History` を一時フォルダーへ写して読み、読んだら消します。読んでいる最中にKiteRecallを強制終了すると写しが一時フォルダーに残ることがあり、10分以上たって次に履歴を読む時に消します。
- TypeSafeへ送るのは、目的文、最大80件の候補のタイトルとホスト名・パス、`keep` の時のホスト名・パス・タイトル・表示文の先頭（最大1800文字）です。表示文ではメールアドレスとすべての数字の並びを伏せます。タイトルとパスはそのまま送ります。URLのクエリとフラグメントは送りません。
- ページを操作するAIが読む内容は、そのAIとモデル提供者の間の扱いになります。

## 開発

開発への参加は[CONTRIBUTING.md](CONTRIBUTING.md)、脆弱性の報告は[SECURITY.md](SECURITY.md)、変更の内容は[CHANGELOG.md](CHANGELOG.md)を参照してください。ライセンスは[MIT License](LICENSE)です。KiteRecallは[kitepon.dev](https://kitepon.dev/)が開発しています。
