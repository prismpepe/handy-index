# Handy Index — 変換した文書・メールを、まとめて全文検索する

[Handy Convert](https://github.com/prismpepe/handy-convert) で Markdown にした、文書・メール・添付ファイルを、**まとめて全文検索する** Windows アプリです（開発中・未公開）。

Python と pywebview で作り（Microsoft Edge の WebView2 の中で動きます）、**通信しません**。索引は、このパソコンの中だけに置き、検索の対象のフォルダーには、何も書きません。

姉妹アプリ: [Handy Convert](https://github.com/prismpepe/handy-convert)・[Handy Markdown Editor](https://github.com/prismpepe/handy-markdown-editor)・[Handy Markdown Viewer](https://github.com/prismpepe/handy-markdown-viewer)

## 方針

- **入れた語を、書き換えない。** 似た語・言い換えで、探さない（正規表現は、選んだときだけ）。
- **見つからない理由を、隠さない。** 索引に入れなかったもの、文字が取れていない書類を、一覧にできる。
- **元のファイルを書き換えない。** 元の文書（Word・PDF・メールなど）は、そのまま開く。
- **OCR・意味検索・AI による回答は、しない。**

## 主な機能

| | |
| --- | --- |
| 検索 | AND / OR / 除外 / 語句、正規表現。日本語は 2 文字ずつの索引で、2 文字の語（総会・修繕）も引ける |
| 絞り込み | 種類・期間・差出人・元文書/添付文書・検索できない書類。並びは、関連の強い順・日付順 |
| まとめて見る | 引用の重複をたたむ。件名（やり取り）で、1 件にまとめる |
| 結果から | 元の文書・Viewer・Editor（一致した行で）を開く |
| 選定リスト・文書目録 | 結果をテーマごとに集めて（選定リスト）、AI に渡す形（目次・出典リンク・要点）／ ブログの原稿の形の「文書目録」として書き出す。個人情報の伏せ字つき |
| コマンドライン | `HandyIndex.exe --search 語 --out 結果.json` で、結果を JSON で受け取る |

使い方は、[取扱説明書](docs/取扱説明書.md)、変更の経緯は、[更新履歴](docs/更新履歴.md) を見てください。

## 動かす・作る

```
..\HandyConvert\.venv\Scripts\python handy_search.py       # 開発中の起動
..\HandyConvert\.venv\Scripts\python -m pytest -q          # 試験
build.cmd                                                  # 試験を通してから、dist\HandyIndex.exe を作る
```

ライセンス: MIT
