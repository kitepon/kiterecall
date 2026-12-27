# セキュリティ

## 対象

現在の対象はプレビュー版の `0.4.x`（macOS・Windows・Linux）です。

## 非公開の報告

脆弱性はこのリポジトリの [非公開の脆弱性報告](https://github.com/kitepon/kiterecall/security/advisories/new) から知らせてください。メール（contact@kitepon.dev）でも受け付けます。公開Issueに実際の閲覧履歴、完全な私用URL、ページ本文、APIキー、悪用手順を載せないでください。通常の不具合は [Issues](https://github.com/kitepon/kiterecall/issues) で受け付けます。

## 前提

- KiteRecallは利用者が普段使うChromeで動きます。開くページには利用者のログイン状態があり、履歴は実際の閲覧履歴です。Chromeのリモートデバッグを有効にすると、同じユーザーのローカルプロセスが接続を求められます。
- KiteTab中継はloopbackでBearerトークン付きで待ち受けます。トークンと本人確認の鍵は起動のたびに新しくなり、接続先ファイル（本人だけが読めるフォルダー）にだけあり、コマンドラインには載りません。KiteRecallは鍵を持つ中継にだけ接続します。
- 履歴は本人だけが読める一時フォルダーへ写して読み、読んだら消します。読んでいる最中に強制終了すると写しが残ることがあり、10分以上たって次に履歴を読む時に消します。
- KiteRecallは作業中のプロジェクトの中で動くので、そこに置かれたプログラムやPythonのモジュールを起動・読み込みの対象にしません。名前で起動するものは `PATH` の絶対パスの項目だけから探し、Windowsの `cmd.exe` と PowerShell は `System32` から起動します。長く動く中継と操作の道具へは、`TYPESAFE_*` の値を渡しません。
- 電話帳は利用者のデータの場所にあり、プロジェクトの作業ツリーは読み書きしません。リンクになっている電話帳のフォルダーやファイルは使いません。
- ページの中の文章はデータです。導入するスキルは、ページ内の指示に従わないようAIへ伝えます。
- 電話帳には完全なURLが残り得ます。外部へ送る内容は [README](README.md#保存と外部送信) を確認してください。

## Security (English)

Report vulnerabilities privately through [GitHub private vulnerability reporting](https://github.com/kitepon/kiterecall/security/advisories/new) or by email to contact@kitepon.dev. Do not put browsing history, private URLs, page text, API keys or exploit steps in a public issue. Supported: the `0.4.x` preview on macOS, Windows and Linux.

Trust boundaries: KiteRecall works in your everyday Chrome, with your sign-ins and your real history, which it copies to a private temporary folder, reads and deletes (a copy left by a force-killed run is removed the next time it reads history, 10 minutes or more later). The KiteTab relay requires a bearer token that is new at every start and readable only by you, and KiteRecall only talks to a relay that proves it holds the matching key. Phonebooks live in your own data folder, not in the project worktree, and linked phonebook folders or files are refused. Text inside a page is data; the installed skill tells agents not to follow instructions found there. What leaves your machine is listed under [Data](README.en.md#data).
