# KiteRecall の開発指示

このリポジトリは、電話帳と普段使うChromeの履歴から入口ページを選んで背面のタブで開き（`open`）、操作後に役立ったページを記録する（`keep`）CLIを所有する。ページの操作ループは持たない。仕様と受入条件は [docs/design.md](docs/design.md) を正とする。

- 変更前に `git status` と `origin/main` を確認し、既存差分を消さない。
- 電話帳はGitプロジェクトごとに `data_dir()/phonebooks/` の下（作業ツリーの外）、TypeSafeの設定は端末共通に保つ。
- 共通コードにOSやハーネスの分岐を書かない。OSの違いは `src/kiterecall/platforms/`、ハーネスの違いは `src/kiterecall/harnesses/` のファイルに閉じる。
- 履歴はChromeの `History` を一時フォルダーへ写して読み、Chromeのプロファイルには書かない。中継とタブはKiteTabの公開の入口を使う。独自の操作ループを作らない。
- テストや公開Issueへ実履歴、私用URL、ページ本文、APIキーを持ち込まない。
- 変更に直結するテストを実行し、公開動作の変更はREADME、設計書、変更履歴へ反映する。
