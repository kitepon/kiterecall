# 開発への参加

不具合や改善案は [Issues](https://github.com/kitepon/kiterecall/issues) で受け付けます。再現手順には公開ページか架空データを使い、閲覧履歴、実際の口座ページ、完全な私用URL、APIキーを貼らないでください。脆弱性は [SECURITY.md](SECURITY.md) の経路で非公開報告してください。

## 開発環境

Python 3.12、`uv`、Node.js、Gitを使います（Node.jsは読み取り式の試験とKiteTabに要ります）。

```sh
uv sync --locked
uv run pytest -q
uv run ruff check .
```

Windowsでは `PYTHONUTF8=1` を付けてテストを実行してください。CLIは実行時に自動でUTF-8モードへ切り替わるので、試験も同じ条件にそろえます。

通常のテストは公開の `example.com` と一時Gitプロジェクトを使い、Chromeの実履歴やTypeSafeのAPIキーを必要としません。実機確認を行う場合は [README](README.md#導入) の設定を使い、結果に私用URLやページ本文を載せないでください。

## OSとハーネス

共通コードに `sys.platform` の分岐や特定ハーネスの事情を書かないでください。OSの違いは `src/kiterecall/platforms/<os>.py`、ハーネスの違いは `src/kiterecall/harnesses/<harness>.py` に閉じます。守る約束は各 `__init__.py` にあり、`tests/test_platforms.py` と `tests/test_harnesses.py` が確かめます。

## 変更の境界

- Chrome履歴は要求時だけ、`History` を本人専用の一時フォルダーへ写して読みます。元のファイルは開いて書き換えず、写しは読んだら消します。強制終了で残った写しは、10分以上たって次に履歴を読む時に消します。
- URLは実際の電話帳または履歴候補から選び、推測で作りません。
- KiteRecallはページを操作しません。操作は呼び出したAIが行い、`keep` で役立ったページだけを記録します。
- KiteTabは公開の入口（CLI、接続先ファイル、CDPの口）だけを使います。
- 電話帳はプロジェクト内のローカルデータです。`kiterecall/bookmarks.json` やenvファイルをコミットしません。

変更に関連するテストを通し、公開動作を変える場合はREADME、設計書、変更履歴を同じPull Requestで更新してください。
