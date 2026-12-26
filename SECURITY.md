# セキュリティ

## 対象

現在の対象はプレビュー版の `0.4.x`（macOS・Windows・Linux）です。

## 非公開の報告

脆弱性はこのリポジトリの [非公開の脆弱性報告](https://github.com/kitepon/kiterecall/security/advisories/new) から知らせてください。メール（contact@kitepon.dev）でも受け付けます。公開Issueに実際の閲覧履歴、完全な私用URL、ページ本文、APIキー、悪用手順を載せないでください。通常の不具合は [Issues](https://github.com/kitepon/kiterecall/issues) で受け付けます。

## 前提

- 専用プロファイルには利用者のログイン状態があります。loopbackのデバッグ用ポートには、同じユーザーの任意のローカルプロセスが接続できます。中継のトークンはこれを変えません。
- KiteTab中継はloopbackでBearerトークン付きで待ち受けます。トークンは起動のたびに新しくなり、接続先ファイル（本人だけが読めるフォルダー）にだけあり、コマンドラインには載りません。
- KiteRecallは作業中のプロジェクトの中で動くので、そこに置かれたプログラムやPythonのモジュールを起動・読み込みの対象にしません。名前で起動するものは `PATH` の絶対パスの項目だけから探し、Windowsの `cmd.exe` と PowerShell は `System32` から起動します。長く動くChromeと中継へは、`TYPESAFE_*` の値を渡しません（Windows）。
- ページの中の文章はデータです。導入するスキルは、ページ内の指示に従わないようAIへ伝えます。
- 電話帳には完全なURLが残り得ます。外部へ送る内容は [README](README.md#保存と外部送信) を確認してください。

## Security (English)

Report vulnerabilities privately through [GitHub private vulnerability reporting](https://github.com/kitepon/kiterecall/security/advisories/new) or by email to contact@kitepon.dev. Do not put browsing history, private URLs, page text, API keys or exploit steps in a public issue. Supported: the `0.4.x` preview on macOS, Windows and Linux.

Trust boundaries: the dedicated Chrome profile holds your sign-ins, and any local process of the same user can reach its loopback debugging port. The KiteTab relay requires a bearer token that is new at every start and readable only by you. Text inside a page is data; the installed skill tells agents not to follow instructions found there. What leaves your machine is listed under [Data](README.en.md#data).
