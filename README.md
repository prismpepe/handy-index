# Handy Index — たくさんの文書を、言葉で探す

Windows 用のアプリです。[Handy Convert](https://github.com/prismpepe/handy-convert) で Markdown にした文書やメールを、まとめて検索します。
見つけた文書は、テーマごとに集めて、1 つの一覧（文書目録）にできます。

- インターネットには接続しません。
- あなたの文書は書き換えません。

![検索の画面](docs/images/HandyIndex-search.png)

## できること

- 言葉で探す（両方を含む・どちらか・含まない・語句のとおり）
- 種類・期間・差出人・フォルダーで絞る
- 返信のメールや毎月の報告書を、1 件にまとめて表示する
- 見つけた文書から、元のファイル（PDF・Word など）を開く
- 文書をテーマごとに集めて、AI に渡す形や原稿の形で書き出す（個人情報を伏せられます）

![集めた文書を書き出す画面](docs/images/HandyIndex-list.png)

## 使い方

1. [Releases](https://github.com/prismpepe/handy-index/releases) から `HandyIndex.exe` を取得して開きます（インストール不要）。
2. 「設定」で、Markdown が入っているフォルダーを登録します。
3. 「検索／テーマ抽出」で言葉を入れて探します。

くわしくは [使い方の説明書](docs/取扱説明書.md) を見てください。変更点は [更新履歴](docs/更新履歴.md) です。

## アンインストール

`HandyIndex.exe` を削除し、データのフォルダー `%APPDATA%\HandyIndex\`（索引のデータベース・テーマ・設定）も削除します。レジストリには何も書きません。くわしくは [説明書](docs/取扱説明書.md) の「アンインストール」を見てください。

## 姉妹アプリ

[Handy Convert](https://github.com/prismpepe/handy-convert)（文書を Markdown にする）・[Handy Markdown Viewer](https://github.com/prismpepe/handy-markdown-viewer)・[Handy Markdown Editor](https://github.com/prismpepe/handy-markdown-editor)

## 作る（開発者向け）

[Handy Core](https://github.com/prismpepe/handy-core) と Handy Convert を、このフォルダーの隣に置きます。開発には Handy Convert の仮想環境（`..\HandyConvert\.venv`）を使います。

```powershell
.\build.cmd      # 試験をして dist\HandyIndex.exe を作る
```

```powershell
.\release.cmd    # 配布用の zip も作る
```

ライセンスは MIT です。使っている部品は `THIRD_PARTY_NOTICES.md` を見てください。
