"""索引と検索の核の試験。Convert の出力の形は、見本として、ここに写してある（Convert の書式が変わったら、ここが落ちて気付ける）。"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hs_doc  # noqa: E402
import hs_index  # noqa: E402
import hs_query  # noqa: E402
import hs_source  # noqa: E402
import hs_text  # noqa: E402

# ---- Convert v0.4 の出力の見本 ----
MAIL = """<!-- Handy Convert 出典
source: 理事会案内.msg
path: F:\\資料\\理事会案内.msg
type: メール
converted: 2026-12-17T10:00:00
converter: Handy Convert
-->

# 第6回理事会のご案内

- **差出人**: 山田 太郎 (yamada@example.com)
- **宛先**: 鈴木 花子 (suzuki@example.com)
- **日時**: 2026-11-15 18:40:38+09:00
- **添付ファイル（2 件）**:

| 添付ファイル | サイズ | Markdown | 状態 |
| --- | --- | --- | --- |
| [議案.pdf](理事会案内_attachments/議案.pdf) | 90 KB | [議案.pdf.md](理事会案内_attachments/議案.pdf.md) | 注意 1 件（文字のないページがあります） |
| [スキャン.pdf](理事会案内_attachments/スキャン.pdf) | 1 MB | | Markdown にしていません: 文字が無く、変換できませんでした |

<!--
変換の注意（Handy Convert。このコメントは、表示されません。検索の対象にしないでください）
- 「議案.pdf」: 文字のないページがあります（3、4 ページ）。画像だけのページは、OCR が必要です。
-->

---

次回の理事会を開催します。修繕積立金の見直しを議題にします。
"""

PDFMD = """<!-- Handy Convert 出典
source: 議案.pdf
path: F:\\資料\\理事会案内.msg
container: 理事会案内.msg
type: PDF
-->

<!-- ページ 1 -->

# 議案

１．修繕積立金の残高報告
２．ＡＢＣ建設の見積

<!-- ページ 2 -->

## 駐車場

駐車場の空き状況は、ゼロ台です。
"""


def put(root, rel, text):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return p


@pytest.fixture
def coll(tmp_path):
    root = str(tmp_path / "docs")
    put(root, "理事会案内.md", MAIL)
    put(root, "理事会案内_attachments/議案.pdf.md", PDFMD)
    put(root, "理事会案内_attachments/議案.pdf", "dummy")
    put(root, "メモ.md", "# 雑記\n\nゴミ出しのルールを決める。\n\n```\n# コードの中の見出し\n```\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("管理組合", [root])
    idx.update("管理組合")
    return idx, root


# ---- 分かち書き ----
def test_日本語は2文字ずつ_英数字は1語_全角半角と大小を統一():
    assert hs_text.tokens("修繕積立金") == ["修繕", "繕積", "積立", "立金"]
    assert hs_text.tokens("ＡＢＣ建設") == ["abc", "建設"]
    assert hs_text.tokens("ゴミ出し、ルール") == ["ゴミ", "ミ出", "出し", "ルー", "ール"]       # 長音は日本語の文字、読点は区切り
    assert hs_text.tokens("abc 修繕") == ["abc", "修繕"]
    assert hs_text.tokens("管") == ["管"]
    assert hs_text.tokens("11月 24日") == ["11", "月", "24", "日"]
    assert hs_text.tokens("ﾗｲｵﾝｽﾞ") == ["ライ", "イオ", "オン", "ンズ"]                          # 半角カナも統一


# ---- 検索の式 ----
def test_検索の式_AND_OR_除外_フレーズ():
    assert hs_query.parse("修繕 総会")[0] == '(("修繕" AND "総会"))'
    assert hs_query.parse("修繕 OR 総会")[0] == '(("修繕") OR ("総会"))'
    assert hs_query.parse('修繕 -ゴミ')[0] == '(("修繕")) NOT ("ゴミ")'
    assert hs_query.parse('"積立金 残高"')[0] == '(("積立 立金 金 残高"))'                 # 空白は、語の区切り（語のあいだの空白を、無いものにはしない）
    assert hs_query.parse("") == ("", [])
    assert hs_query.parse("管")[0] == '(("管"*))'                                # 1 文字は、前方一致
    assert hs_query.parse("第２５期")[0] == '(("第 25 期"*))'
    assert hs_query.parse("修繕25")[0] == '(("修繕 繕 25"))'
    with pytest.raises(hs_query.QueryError):
        hs_query.parse("-ゴミ")
    assert hs_query.parse("a")[0] == '(("a"))'                                 # 英数字は 1 文字から


# ---- 文書の読み取り ----
def test_出典_注意_メール_区画を読む():
    info = hs_doc.read("理事会案内.md", MAIL)
    assert info["origin"]["source"] == "理事会案内.msg" and info["kind"] == "メール"
    assert info["mail"]["from"].startswith("山田 太郎") and info["mail"]["date"].startswith("2026-11-15")
    assert info["mail"]["attach_count"] == 2
    assert info["mail"]["attachments"][0] == {"name": "議案.pdf", "orig": "理事会案内_attachments/議案.pdf", "md": "理事会案内_attachments/議案.pdf.md"}
    assert info["unsearchable"] is True and "文字のないページ" in info["notes"][0]
    body = " ".join(t for _, _, t in info["sections"])
    assert "変換の注意" not in body and "Handy Convert 出典" not in body           # コメントは、本文に入れない
    pdf = hs_doc.read("議案.pdf.md", PDFMD)
    assert pdf["origin"]["container"] == "理事会案内.msg" and pdf["kind"] == "PDF"
    assert [(h, ln) for h, ln, _ in pdf["sections"] if h] == [("議案", 10), ("駐車場", 17)]       # 見出しの行番号（コメントの行も数える）
    assert hs_doc.read("a.md", "# コード\n```\n# 見出しではない\n```\n")["sections"][0][0] == "コード"
    assert len(hs_doc.read("a.md", "# コード\n```\n# 見出しではない\n```\n")["sections"]) == 1


# ---- 索引と検索 ----
def test_2文字の語_全角半角_AND_OR_除外_フレーズ(coll):
    idx, root = coll
    titles = lambda q, **k: sorted(r["title"] for r in idx.search(q, **k))
    assert titles("修繕") == ["第6回理事会のご案内", "議案"]
    assert titles("abc建設") == ["議案"]                                         # 全角の ＡＢＣ に当たる
    assert titles("ＡＢＣ 建設") == ["議案"]
    assert titles("修繕 駐車場") == []                                           # 区画をまたぐ AND は、当たらない（区画の中で判定）
    assert titles("駐車場 ゼロ台") == ["議案"]
    assert titles("ゴミ OR 駐車場") == ["議案", "雑記"]
    assert titles("修繕 -見積") == ["第6回理事会のご案内"]                        # 議案は見積を含むので除く
    assert titles('"積立金の見直し"') == ["第6回理事会のご案内"]
    assert titles("コードの中の見出し") == ["雑記"]
    assert titles("存在しない語") == []


def test_結果は_題_見出し_行_前後の文を持ち_行番号は_元の行(coll):
    idx, root = coll
    r = [x for x in idx.search("駐車場の空き") if x["title"] == "議案"][0]
    assert r["heading"] == "駐車場" and r["line"] == 17 and "空き状況" in r["snippet"]
    assert r["origin"]["container"] == "理事会案内.msg" and r["kind"] == "PDF"
    r2 = idx.search("見直し")[0]
    assert "修繕積立金の見直し" in r2["snippet"] and r2["kind"] == "メール"
    assert idx.search("題で探す") == [] and idx.search("雑記")[0]["title"] == "雑記"           # 題でも見つかる


def test_絞り込み_種類_期間_差出人_添付_検索できない書類(coll):
    idx, root = coll
    assert [r["title"] for r in idx.search("理事会", kinds=["メール"])] == ["第6回理事会のご案内"]
    assert idx.search("修繕", kinds=["PDF"])[0]["title"] == "議案"
    assert [r["title"] for r in idx.search("理事会", date_from="2026-11-01", date_to="2026-11-30")] == ["第6回理事会のご案内"]
    assert idx.search("理事会", date_from="2026-12-01") == [] or all(r["kind"] != "メール" for r in idx.search("理事会", date_from="2026-12-01"))
    assert [r["title"] for r in idx.search("理事会", sender="yamada")] == ["第6回理事会のご案内"]
    assert [r["title"] for r in idx.search("修繕", scope="attach")] == ["議案"]                       # 添付文書だけ
    assert [r["title"] for r in idx.search("修繕", scope="main")] == ["第6回理事会のご案内"]          # 元文書だけ
    assert len(idx.search("修繕", scope=None)) == 2 and idx.search("修繕", scope="none") == []
    un = idx.search("", unsearchable_only=True)                                  # 語なしで、「検索できない書類」だけの一覧
    assert [r["title"] for r in un] == ["第6回理事会のご案内"]
    assert idx.stats()["unsearchable"] == 1
    assert [r["title"] for r in idx.search("修繕", folder="理事会案内_attachments")] == ["議案"]


def test_更新_差分_変更_削除_上限(coll, tmp_path):
    idx, root = coll
    s = idx.update("管理組合")
    assert (s["added"], s["updated"], s["unchanged"], s["removed"]) == (0, 0, 3, 0)          # 変わらなければ、読み直さない
    p = put(root, "メモ.md", "# 雑記\n\n新しい語はコンクリートです。\n")
    os.utime(p, (time.time() + 5, time.time() + 5))
    put(root, "新規.md", "# 新規\n\n追加した文書\n")
    os.remove(os.path.join(root, "理事会案内_attachments", "議案.pdf.md"))
    s = idx.update("管理組合")
    assert (s["added"], s["updated"], s["removed"]) == (1, 1, 1)
    assert idx.search("ゴミ") == [] and [r["title"] for r in idx.search("コンクリート")] == ["雑記"]
    assert idx.search("議案書") == [] and [r["title"] for r in idx.search("追加")] == ["新規"]
    big = put(root, "巨大.md", "# 巨大\n\n" + "あ" * (hs_index.MAX_FILE + 10))
    idx.update("管理組合")
    assert any(x["path"] == big and "大きすぎます" in x["reason"] for x in idx.skipped())     # 入れなかった理由が残る
    assert idx.search("巨大") == [] or all(r["title"] != "巨大" for r in idx.search("巨大"))


def test_変換前の原本md_は_変換結果が隣にあるとき_重複として入れない(tmp_path):
    root = str(tmp_path / "d")
    put(root, "m_attachments/メモ.md", "# 原本\n\n固有語アルファ\n")
    put(root, "m_attachments/メモ.md.md", "<!-- Handy Convert 出典\nsource: メモ.md\ncontainer: m.eml\n-->\n\n# 原本\n\n固有語アルファ\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root])
    idx.update("c")
    rs = idx.search("固有語アルファ")
    assert len(rs) == 1 and rs[0]["rel"].endswith("メモ.md.md")
    assert any("原本" in x["reason"] for x in idx.skipped())


def test_元の文書を求める_隣の原本_出典_名前の規則(tmp_path):
    d = str(tmp_path)
    for n in ("a.pdf", "a.pdf.md", "b.docx", "b.md", "mail.msg", "mail.md", "x.md"):
        open(os.path.join(d, n), "w").close()
    assert hs_source.original_of(os.path.join(d, "a.pdf.md")) == (os.path.join(d, "a.pdf"), "隣の原本")
    assert hs_source.original_of(os.path.join(d, "b.md")) == (os.path.join(d, "b.docx"), "名前の規則")
    assert hs_source.original_of(os.path.join(d, "mail.md")) == (os.path.join(d, "mail.msg"), "名前の規則")
    assert hs_source.original_of(os.path.join(d, "x.md"), {"path": os.path.join(d, "mail.msg")}) == (os.path.join(d, "mail.msg"), "出典（元のパス）")
    p, how = hs_source.original_of(os.path.join(d, "x.md"), {"path": os.path.join(d, "mail.msg"), "container": "mail.msg"})
    assert how == "出典（入れ物）"
    assert hs_source.original_of(os.path.join(d, "none.md")) == (None, "")


def test_検索語は変えない_空白をまたぐ語は_正規表現で探す(tmp_path):
    import handy_search
    root = str(tmp_path / "d")
    put(root, "a.pdf.md", "# くらしスクエア ダウンローダー\n\n自動的にダウン\nロードするアプリです。電話は 03-1234-5678 です。\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root])
    idx.update("c")
    assert idx.search("スクエアダウンローダ") == []                         # 語は、そのまま探す（空白を勝手に無視しない）
    assert len(idx.search("スクエア", regex=False)) == 1
    assert len(idx.search(r"スクエア\s*ダウンローダ", regex=True)) == 1      # 正規表現は、本文をそのまま読む
    assert len(idx.search(r"ダウン\s*ロード", regex=True)) == 1
    assert len(idx.search(r"0\d-\d{4}-\d{4}", regex=True)) == 1
    assert idx.search(r"ダウンロード", regex=True) == []
    with pytest.raises(hs_query.QueryError):
        idx.search("(", regex=True)
    assert "<mark>ダウン\nロード</mark>" in handy_search._mark_re("自動的にダウン\nロードする", r"ダウン\s*ロード")


def test_ファイル名でも見つかる_索引の版が変わると作り直す(tmp_path):
    root = str(tmp_path / "d")
    put(root, "くらしスクエアダウンローダー.pdf.md", "# 取扱説明\n\n本文には、その語がありません。\n")
    db = str(tmp_path / "i.db")
    idx = hs_index.Index(db)
    idx.set_collection("c", [root])
    idx.update("c")
    assert len(idx.search("くらしスクエアダウンローダ")) == 1
    idx.db.execute("UPDATE meta SET v='0' WHERE k='ver'"); idx.db.commit(); idx.close()      # 古い版の索引を装う
    idx = hs_index.Index(db)
    assert idx.stats()["docs"] == 0 and "c" in idx.collections()                                # 文書の索引は空に、対象の設定は残る
    idx.update("c")
    assert len(idx.search("くらしスクエアダウンローダ")) == 1


def test_差し替えの検出_管理ファイル無しで_表と更新日時から(tmp_path):
    import hs_refresh
    d = tmp_path / "out"
    att = d / "メール_attachments"
    att.mkdir(parents=True)
    md = d / "メール.md"
    (att / "契約書.pdf").write_bytes(b"scan")
    (att / "見積書.docx").write_bytes(b"docx")
    (att / "見積書.docx.md").write_text("# 見積", encoding="utf-8")
    md.write_text("# メール\n\n| 添付ファイル | サイズ | Markdown | 状態 |\n| --- | --- | --- | --- |\n"
                  "| [契約書.pdf](メール_attachments/契約書.pdf) | 1 KB | | Markdown にしていません: 文字が無く |\n"
                  "| [見積書.docx](メール_attachments/見積書.docx) | 1 KB | [見積書.docx.md](メール_attachments/見積書.docx.md) | |\n", encoding="utf-8")
    t = time.time()
    for p in (att / "契約書.pdf", att / "見積書.docx", att / "見積書.docx.md", md):
        os.utime(p, (t, t))
    assert hs_refresh.analyze(str(md))["pairs"] == []                                      # 変換したままなら、差し替え無し
    (att / "契約書.pdf").write_bytes(b"ocr")
    os.utime(att / "契約書.pdf", (t + 60, t + 60))
    assert hs_refresh.analyze(str(md))["pairs"] == [("メール_attachments/契約書.pdf", "メール_attachments/契約書.pdf")]
    assert hs_refresh.find_changes([str(d)])[0]["pairs"]
    # 反映後（Markdown が新しくなる）は、差し替えとして数えない。フォルダーを移しても、同じ
    os.utime(md, (t + 120, t + 120))
    assert hs_refresh.analyze(str(md))["pairs"] == []
    # 名前が変わった場合: 無くなったもの 1 つ + 新しいもの 1 つ
    os.remove(att / "契約書.pdf")
    (att / "契約書_ocr.pdf").write_bytes(b"x")
    assert hs_refresh.analyze(str(md))["pairs"] == [("メール_attachments/契約書.pdf", "メール_attachments/契約書_ocr.pdf")]
    # 決まらないときは、何もしない
    (att / "別.pdf").write_bytes(b"y")
    r = hs_refresh.analyze(str(md))
    assert r["pairs"] == [] and len(r["undecided"]) == 3 - 1 + 0 or r["pairs"] == [] and r["undecided"]


def test_正規表現でも_ファイル名で見つかる(tmp_path):
    root = str(tmp_path / "d")
    put(root, "くらしスクエアダウンローダー.pdf.md", "# 取扱説明\n\n本文には、その語がありません。\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root])
    idx.update("c")
    assert len(idx.search("くらしスクエアダウンローダ", regex=True)) == 1
    assert len(idx.search(r"くらし\s*スクエア.*\.pdf", regex=True)) == 1
    assert idx.search("くらしスクエアダウンローダ", regex=False)[0]["title"] == "取扱説明"


def test_表示名に角かっこがあっても_添付の行を読める():
    import hs_refresh
    text = "| 添付ファイル | サイズ | Markdown | 状態 |\n| --- | --- | --- | --- |\n| [理事会報告[105].pdf](<a_attachments/理事会報告[105].pdf>) | 1 KB | [理事会報告[105].pdf.md](<a_attachments/理事会報告[105].pdf.md>) | |\n"
    assert hs_refresh.rows_of(text) == [{"file": "a_attachments/理事会報告[105].pdf", "md": "a_attachments/理事会報告[105].pdf.md", "derived": False}]


def test_すべて表示_語なしで絞り込みに合う文書を全部_新しい順(coll):
    idx, root = coll
    r = idx.search("")
    assert len(r) == 3 and idx.last_total == 3
    mails = [x for x in r if x["from"]]
    assert [x["date"] for x in mails] == sorted((x["date"] for x in mails), reverse=True)        # 家族（元文書と添付）の並びは、親の日付の新しい順
    assert len(idx.search("", scope="attach")) == 1 and len(idx.search("", kinds=["メール"])) == 1
    assert len(idx.search("", limit=2)) == 2 and idx.last_total == 3


def test_正規表現は_既定で大文字小文字を区別せず_指定すると区別する(tmp_path):
    import handy_search
    root = str(tmp_path / "d")
    put(root, "a.md", "# メモ\n\nPDF と pdf と Pdf を書きます。\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root])
    idx.update("c")
    assert len(idx.search("PDF", regex=True)) == 1                          # 既定: 区別しない
    assert len(idx.search("PDF", regex=True, case=False)) == 1
    assert len(idx.search("PDF", regex=True, case=True)) == 1               # 大文字の PDF がある
    assert idx.search("PDf", regex=True, case=True) == []                   # 区別すると、無い
    assert len(idx.search("PDf", regex=True, case=False)) == 1
    html = handy_search._mark_re("PDF と pdf", "pdf", True)
    assert html.count("<mark>") == 1 and "<mark>pdf</mark>" in html
    assert handy_search._mark_re("PDF と pdf", "pdf").count("<mark>") == 2


def test_ほかのアプリは_専用フォルダーの並びからも見つかる_指定もできる(tmp_path, monkeypatch):
    import handy_search
    for sub, exe in (("HandyIndex", "HandyIndex.exe"), ("MarkdownEditor", "MarkdownEditor.exe"), ("MarkdownViewer/dist", "MarkdownViewer.exe")):
        d = tmp_path / sub
        d.mkdir(parents=True)
        (d / exe).write_bytes(b"x")
    monkeypatch.setattr(handy_search, "_here", lambda: str(tmp_path / "HandyIndex"))
    assert handy_search._exe_candidates("MarkdownEditor.exe")[1] == str(tmp_path / "MarkdownEditor" / "MarkdownEditor.exe")
    api = handy_search.Api()
    found = {a["key"]: a["found"] for a in api.get_apps()}
    assert found["editor_path"].endswith("MarkdownEditor.exe")                 # 並びの専用フォルダー
    assert found["viewer_path"].endswith("MarkdownViewer.exe")                 # 並びの専用フォルダーの dist
    assert found["convert_path"] == ""                                         # 無い
    saved = {}
    monkeypatch.setattr(api, "set_prefs", lambda p: saved.update(p))
    assert "error" in api.set_app_path("convert_path", str(tmp_path / "無い.exe"))
    exe = tmp_path / "別の場所" / "HandyConvert.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"x")
    assert api.set_app_path("convert_path", str(exe)) == {"ok": True} and saved == {"convert_path": str(exe)}


def test_すべて表示は_続きを足して見られる_添付が新しくても元文書が出る(tmp_path):
    root = str(tmp_path / "d")
    for i in range(5):
        put(root, "メール%d.md" % i, "# メール%d\n\n- **日時**: 2011-03-%02d 10:00:00+09:00\n\n本文\n" % (i, i + 1))
        put(root, "メール%d_attachments/資料.docx.md" % i, "# 資料%d\n\n添付の本文\n" % i)
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root])
    idx.update("c")
    first = idx.search("", scope=None, limit=4)
    assert idx.last_total == 10 and len(first) == 4
    rest = idx.search("", scope=None, limit=4, offset=4)
    third = idx.search("", scope=None, limit=4, offset=8)
    allr = first + rest + third
    assert len(allr) == 10 and len({d["doc_id"] for d in allr}) == 10          # 続きを足せば、全部が、重ならずに出る
    assert sum(1 for d in allr if "_attachments" not in d["rel"]) == 5         # 元文書も、全部出る
    assert idx.search("", scope="main", limit=100)[0]["rel"].endswith(".md")


def test_元文書と添付文書は続けて並ぶ_家族の順は親の日付_添付の日付は使わない(tmp_path):
    root = str(tmp_path / "d")
    put(root, "古いメール.md", "# 古いメール\n\n- **差出人**: a (a@example.com)\n- **日時**: 2011-03-01 10:00:00+09:00\n\n本文です\n")
    put(root, "古いメール_attachments/B.pdf.md", "# B\n\n添付です\n")
    put(root, "古いメール_attachments/A.docx.md", "# A\n\n添付です\n")
    put(root, "新しいメール.md", "# 新しいメール\n\n- **差出人**: a (a@example.com)\n- **日時**: 2026-12-01 10:00:00+09:00\n\n本文です\n")
    put(root, "新しいメール_attachments/C.pdf.md", "# C\n\n添付です\n")
    put(root, "メモ.md", "# メモ\n\n本文です\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root])
    idx.update("c")
    import sqlite3
    idx.db.execute("UPDATE docs SET date='2026-12-17' WHERE rel LIKE '%attachments%'")        # 添付の日付は、変換した日（新しい）
    idx.db.commit()
    rels = [d["rel"] for d in idx.search("", limit=50)]
    assert rels.index("新しいメール.md") + 1 == rels.index("新しいメール_attachments/C.pdf.md")      # 元文書の次に添付
    old = rels.index("古いメール.md")
    assert rels[old + 1:old + 3] == ["古いメール_attachments/A.docx.md", "古いメール_attachments/B.pdf.md"]   # 添付は名前順
    assert rels.index("新しいメール.md") < old                                                    # 家族は、親の日付で新しい順（添付の変換日ではなく）
    olds = [d["rel"] for d in idx.search("", limit=50, order="oldest")]
    assert olds.index("古いメール.md") < olds.index("新しいメール.md")
    hit = [d["rel"] for d in idx.search("です", limit=50)]
    i = hit.index("古いメール.md")
    assert set(hit[i + 1:i + 3]) == {"古いメール_attachments/A.docx.md", "古いメール_attachments/B.pdf.md"}   # 検索（関連の強さ）でも、家族は続く
    assert next(d for d in idx.search("", limit=50) if "C.pdf" in d["rel"])["is_att"] is True


def test_詳細に出す画像は_本文の埋め込みと添付の画像_外部やデータは出さない(tmp_path):
    import handy_search
    png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
    (tmp_path / "m_images").mkdir()
    (tmp_path / "m_attachments").mkdir()
    (tmp_path / "m_images" / "図 1.png").write_bytes(png)
    (tmp_path / "m_attachments" / "写真.jpg").write_bytes(png)
    (tmp_path / "m_attachments" / "資料.pdf").write_bytes(b"x")
    d = {"path": str(tmp_path / "m.md"), "attachments": [{"name": "写真.jpg", "orig": "m_attachments/%E5%86%99%E7%9C%9F.jpg"}, {"name": "資料.pdf", "orig": "m_attachments/資料.pdf"}]}
    text = "本文\n\n![図](<m_images/図 1.png>)\n\n![外部](https://example.com/a.png)\n\n![データ](data:image/png;base64,AAAA)\n\n![無い](m_images/無い.png)\n"
    r = handy_search.Api()._images_of(d, text)
    kinds = [(x["kind"], x["name"]) for x in r["items"]]
    assert kinds == [("embedded", "図"), ("attachment", "写真.jpg")]               # 外部・データ URI・無いファイル・PDF は出さない
    assert all(x["src"].startswith("data:image/") for x in r["items"]) and r["more"] == 0
    assert handy_search.Api().open_image(str(tmp_path / "m_attachments" / "資料.pdf")) == {"error": "画像のファイルがありません。"}


def test_メールの添付の表は_名前に括弧が入っていても読める(tmp_path):
    import hs_doc
    text = ("# 件名\n\n- **差出人**: a (a@example.com)\n- **日時**: 2026-08-06 16:27:21+09:00\n- **添付ファイル（2 件）**:\n\n"
            "| 添付ファイル | サイズ | Markdown | 状態 |\n| --- | --- | --- | --- |\n"
            "| [IMG_4057.jpeg](<件名 (1)_attachments/IMG_4057.jpeg>) | 1.1 MB |  | 変換の対象外 |\n"
            "| [資料.pdf](<件名 (1)_attachments/資料.pdf>) | 20 KB | [資料.pdf.md](<件名 (1)_attachments/資料.pdf.md>) | 変換済み |\n\n---\n\n本文\n")
    m = hs_doc.parse_mail(text.split("\n"))
    assert [a["name"] for a in m["attachments"]] == ["IMG_4057.jpeg", "資料.pdf"]
    assert m["attachments"][0]["orig"] == "<件名 (1)_attachments/IMG_4057.jpeg>" and m["attachments"][1]["md"].endswith("資料.pdf.md>")


def test_メールの引用の重複は_元のメールの下にまとめる_消さずに開ける(tmp_path):
    root = str(tmp_path / "d")
    line = "排水管の洗浄は来月の十日に実施する予定です"
    put(root, "元.md", "# 洗浄のお知らせ\n\n- **差出人**: A\n- **日時**: 2026-01-01 10:00:00+09:00\n\n%s\n" % line)
    for i in range(3):
        put(root, "返信%d.md" % i, "# Re 洗浄のお知らせ\n\n- **差出人**: B\n- **日時**: 2026-01-0%d 10:00:00+09:00\n\n了解です。\n\n> %s\n" % (i + 2, line))
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root])
    idx.update("c")
    r = idx.search("排水管の洗浄", limit=100)
    assert len(r) == 1 and r[0]["rel"] == "元.md" and len(r[0]["quoted_in"]) == 3 and idx.last_folded == 3
    assert len(idx.search("排水管の洗浄", limit=100, fold=False)) == 4          # まとめない設定なら、全部が一覧に出る
    # 元が無いとき: いちばん古い引用が代表になる
    os.remove(os.path.join(root, "元.md"))
    idx.update("c")
    r = idx.search("排水管の洗浄", limit=100)
    assert len(r) == 1 and r[0]["rel"] == "返信0.md" and len(r[0]["quoted_in"]) == 2


def test_やり取りでまとめる_件名のRe_Fwdを除く_日付が離れても同じ_消さずに入れる(tmp_path):
    root = str(tmp_path / "d")
    def mail(name, subj, day, body):
        put(root, name, "# %s\n\n- **差出人**: A\n- **日時**: %s 10:00:00+09:00\n\n%s\n" % (subj, day, body))
    mail("a.md", "排水管の洗浄のお知らせ", "2026-01-01", "排水管の洗浄について。")
    mail("b.md", "Re: 排水管の洗浄のお知らせ", "2026-01-03", "排水管の洗浄、了解です。排水管。")
    mail("c.md", "RE：Fwd: 排水管の洗浄のお知らせ", "2026-01-05", "排水管の洗浄の件。")
    mail("d.md", "排水管の洗浄のお知らせ", "2026-09-01", "排水管の洗浄について、秋の分です。")       # 8 か月後でも、同じやり取り
    mail("e.md", "別件", "2026-01-02", "排水管の別の話です。")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root])
    idx.update("c")
    r = idx.search("排水管", limit=100, thread=True)
    assert len(r) == 2 and idx.last_threaded == 3 and idx.last_total == 2
    big = [d for d in r if d.get("thread")]
    assert len(big) == 1 and len(big[0]["thread"]) == 3 and {d["rel"] for d in big[0]["thread"]} | {big[0]["rel"]} == {"a.md", "b.md", "c.md", "d.md"}
    assert [d["date"] for d in big[0]["thread"]] == sorted(d["date"] for d in big[0]["thread"])       # 日付順
    assert len(idx.search("排水管", limit=100, thread=False)) == 5                                    # まとめない設定なら、全部


def _版(tmp_path, files):
    root = str(tmp_path / "v")
    for name, body in files.items():
        put(root, name, body)
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    return idx, root


SAME = "ダークモードは、設定の「表示」から、いつでも切り替えられます。"


def test_版違いの同じ記述は_最新の版の下にまとまり_違う記述は残る(tmp_path):
    idx, root = _版(tmp_path, {"説明 v1.md": "# 説明\n\n%s\n" % SAME, "説明 v2.md": "# 説明\n\n%s\n" % SAME,
                              "説明 v3.md": "# 説明\n\n%s\n" % SAME, "別記.md": "# 別記\n\nダークモードの色は、設定で変えられるように、あとから変わりました。\n"})
    for rel, day in (("説明 v1.md", 1), ("説明 v2.md", 2), ("説明 v3.md", 3), ("別記.md", 4)):
        os.utime(os.path.join(root, rel), (1700000000 + day * 86400, 1700000000 + day * 86400))
    idx.update("c")
    r = idx.search("ダークモード", coll="c", fold=True)
    rels = sorted(d["rel"] for d in r)
    assert rels == ["別記.md", "説明 v3.md"] and idx.last_total == 2                  # 最新の版が代表。記述が違う別記は、まとめない
    rep = next(d for d in r if d["rel"] == "説明 v3.md")
    assert [x["rel"] for x in rep["same_in"]] == ["説明 v2.md", "説明 v1.md"] and idx.last_versions == 2   # 新しい順
    assert len(idx.search("ダークモード", coll="c", fold=False)) == 4                  # チェックを外せば、そのまま


def test_版違いの選定リストは_メールと添付と短い鍵には働かない(tmp_path):
    mail = "# 件名\n\n- **差出人**: A\n- **日時**: 2026-01-01 10:00:00+09:00\n\n%s\n"
    idx, _ = _版(tmp_path, {"a.md": mail % SAME, "b.md": mail % SAME.replace("ダーク", "ダーク"), "短1.md": "# 短\n\nダーク\n", "短2.md": "# 短\n\nダーク\n"})
    assert len(idx.search("ダークモード", coll="c", fold=True)) == 2                    # メールは、そのまま（引用でない同文も、まとめない）
    assert len(idx.search("ダーク", coll="c", fold=True)) == 4                          # 短い行は、まとめない


def test_題だけに語がある版違いも_版の番号を無視して_まとまる(tmp_path):
    idx, root = _版(tmp_path, {"仕様 v1.1.0.md": "# Handy Editor v1.1.0\n\n本文は別の話です。\n", "仕様 v1.2.0.md": "# Handy Editor v1.2.0\n\nこちらの本文も、違う話です。\n",
                              "仕様 v1.3.0.md": "# Handy Editor v1.3.0\n\nさらに、違う話です。\n"})
    for n in (1, 2, 3):
        os.utime(os.path.join(root, "仕様 v1.%d.0.md" % n), (1700000000 + n * 86400,) * 2)
    idx.update("c")
    r = idx.search("Editor", coll="c", fold=True)
    assert [d["rel"] for d in r] == ["仕様 v1.3.0.md"] and len(r[0]["same_in"]) == 2


def test_本文の行は_版の番号も含めて比べる(tmp_path):
    body = "# 説明\n\n版 %s では、夜間の照明を自動で切り替えられるようになりました。\n"
    idx, _ = _版(tmp_path, {"a.md": body % "v1.2", "b.md": body % "v1.3"})
    assert len(idx.search("夜間", coll="c", fold=True)) == 2


def test_フォルダー変換の中身は_添付ではなく元文書で_原本は出典のパス(tmp_path):
    root = str(tmp_path / "v")
    orig = str(tmp_path / "実ファイル.txt")
    open(orig, "w", encoding="utf-8").write("x")
    head = "<!-- Handy Convert 出典\nsource: 実ファイル.txt\npath: %s\ncontainer: 入出金 › 請求書\nvia: フォルダー\ntype: テキスト\n-->\n" % orig
    put(root, "入出金.md", "<!-- Handy Convert 出典\nsource: 入出金\ntype: フォルダー\n-->\n# 入出金\n\n## 内容\n\n| 場所 | 種類 |\n| --- | --- |\n| 請求書/ | フォルダー |\n")
    put(root, "入出金_files/請求書_files/実ファイル.txt.md", head + "# 領収\n\n夜間の照明の領収書です。\n")
    put(root, "入出金_files/請求書_files/別.txt.md", head.replace("実ファイル", "別") + "# 領収2\n\n夜間の照明の領収書、その 2 です。\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    main = idx.search("領収書", coll="c", scope="main", fold=False)
    assert sorted(d["title"] for d in main) == ["領収", "領収2"]                  # 「元文書」だけの絞り込みに残る
    assert idx.search("領収書", coll="c", scope="attach", fold=False) == []
    assert all(not d["is_att"] for d in idx.search("領収書", coll="c", fold=False))
    import hs_source
    d = next(x for x in main if x["title"] == "領収")
    assert hs_source.original_of(d["path"], d["origin"])[0] == orig
    assert next(iter(idx.db.execute("select kind from docs where rel='入出金.md'")))[0] == "フォルダー"


def _フォルダー変換の見本(tmp_path):
    root = str(tmp_path / "v")
    def doc(rel, folder, title, body, src):
        orig = str(tmp_path / "原本" / src)
        os.makedirs(os.path.dirname(orig), exist_ok=True)
        open(orig, "w", encoding="utf-8").write("x")
        os.utime(orig, (1700000000, 1700000000))
        put(root, rel, "<!-- Handy Convert 出典\nsource: %s\npath: %s\ncontainer: %s\nvia: フォルダー\ntype: テキスト\n-->\n# %s\n\n%s\n" % (src, orig, folder, title, body))
    put(root, "管理.md", "<!-- Handy Convert 出典\nsource: 管理\ntype: フォルダー\n-->\n# 管理\n\n## 内容\n\n| 場所 |\n| --- |\n| 議事録/ |\n")
    put(root, "管理_files/議事録.md", "<!-- Handy Convert 出典\nsource: 議事録\ntype: フォルダー\nvia: フォルダー\n-->\n# 議事録\n\n## 内容\n\n| 場所 |\n| --- |\n| 第1回.txt |\n")
    doc("管理_files/議事録_files/第1回.txt.md", "管理 › 議事録", "第1回", "修繕の審議をした。", "第1回.txt")
    doc("管理_files/議事録_files/第2回.txt.md", "管理 › 議事録", "第2回", "総会の準備をした。", "第2回.txt")
    doc("管理_files/通知_files/案内.txt.md", "管理 › 通知", "案内", "議事録を掲示します。", "案内.txt")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    return idx


def test_フォルダー変換_目次は結果に並べず_フォルダー名では当たらず_同じフォルダーが続き_日付は原本(tmp_path):
    idx = _フォルダー変換の見本(tmp_path)
    r = idx.search("議事録", coll="c", fold=False, order="relevance")
    assert all(d["kind"] != "フォルダー" for d in r)                         # 目次（案内役）は、並べない
    assert [d["title"] for d in r] == ["案内"]                                 # フォルダー「議事録」の中でも、本文に語の無いものは出ない
    assert all(d["date"] == hs_index._iso(1700000000) for d in r)               # 日付は、変換した日でなく、原本の更新日
    assert {d["title"] for d in idx.search("議事録", coll="c", kinds=["フォルダー"], fold=False)} == {"管理", "議事録"}       # 種類で選べば、目次も出る
    assert len(idx.search("", coll="c", fold=False)) == 3                    # すべて表示でも、目次は並べない


def _月違いの見本(tmp_path):
    root = str(tmp_path / "v")
    def doc(rel, folder, title, body):
        orig = str(tmp_path / "原本" / rel)
        os.makedirs(os.path.dirname(orig), exist_ok=True)
        open(orig, "w", encoding="utf-8").write("x")
        put(root, rel, "<!-- Handy Convert 出典\nsource: %s\npath: %s\ncontainer: %s\nvia: フォルダー\ntype: テキスト\n-->\n# %s\n\n%s\n" % (os.path.basename(rel), orig, folder, title, body))
    for ym in ("2025年10月", "2025年11月", "2025年12月"):
        doc("a_files/入出金明細書 (%s).md" % ym[-3:-1], "管理 › 入出金 › 2025 › " + ym[-3:-1], "入出金明細書 " + ym, "管理費の入金。残高は %s のとおり。" % ym)
    doc("a_files/修繕計画.md", "管理 › 修繕", "修繕計画", "入金の予定を記す。")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    return idx


def test_メール以外も_題から年月を除いた名前が同じなら_系列としてまとめる_場所で絞れる(tmp_path):
    idx = _月違いの見本(tmp_path)
    r = idx.search("入金", coll="c", fold=False, thread=True)
    assert len(r) == 2 and idx.last_series == 2                                # 明細書の 3 件が 1 件に（修繕計画は別）
    rep = next(d for d in r if d["title"].startswith("入出金明細書"))
    assert rep["title"].endswith("2025年12月") and [x["title"][-8:] for x in rep["series"]] == ["2025年11月", "2025年10月"]      # 代表は最新、ほかは新しい順
    assert len(idx.search("入金", coll="c", fold=False, thread=False)) == 4      # まとめないときは、4 件
    assert [d["title"] for d in idx.search("入金", coll="c", fold=False, place="管理 › 修繕")] == ["修繕計画"]
    assert len(idx.search("入金", coll="c", fold=False, place="管理 › 入出金")) == 3     # 場所は、その下すべて
    assert idx.places("c") == sorted(["管理", "管理 › 入出金", "管理 › 入出金 › 2025", "管理 › 修繕"])


def test_原本へのリンクの行は_索引に入れない_パスの中の語で全文書が当たらない(tmp_path):
    root = str(tmp_path / "v")
    put(root, "a.md", "<!-- Handy Convert 出典\nsource: a.pdf\ntype: PDF\n-->\n# 請求\n\n原本: [a.pdf](<file:///F:/@資料/メール/a.pdf>)\n\n本文です。\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    assert idx.search("メール", coll="c") == []                          # パスの中の語では、当たらない
    d = idx.search("本文", coll="c")[0]
    assert d["line"] >= 1 and idx.search("請求", coll="c")                  # 本文・題は、探せる（行番号は、変わらない）


def test_相対パスの原本リンクの行も_索引に入れない():
    import hs_doc
    t = "# 題\n\n原本: [請求 書.pdf](<../原本/請求 書.pdf>)\n本文\n"
    assert "原本" not in hs_doc.strip_comments(t) and hs_doc.strip_comments(t).count("\n") == t.count("\n")


def test_どの文書にもある行だけが同じでも_名前が違えば版違いにしない(tmp_path):
    boiler = "分類は [戦史](https://example.com/category/a) [映画](https://example.com/category/b) です。"
    idx, _ = _版(tmp_path, {"映画の話.md": "# 映画の話\n\n%s\n" % boiler, "戦車の話.md": "# 戦車の話\n\n%s\n" % boiler})
    assert len(idx.search("戦史", coll="c", fold=True)) == 2


def test_まとめて足すと_下にたたんだ版も入り_代表を外すと入らない(tmp_path):
    import types
    import handy_search
    import hs_theme
    idx, _ = _版(tmp_path, {"説明 v1.md": "# 説明\n\n%s\n" % SAME, "説明 v2.md": "# 説明\n\n%s\n" % SAME, "別記.md": "# 別記\n\nダークモードの色の話です。\n"})
    th = hs_theme.Themes(idx)
    run = lambda p, limit, off: idx.search("ダークモード", coll="c", limit=limit, offset=off, fold=True)
    api = types.SimpleNamespace(th=th, _run_search=run)
    handy_search.Api.theme_add_search(api, "c", "全部", "", {"q": "ダークモード"})
    assert th.summary("c")["clips"] == 3
    shown = run({}, 100, 0)                                      # 画面に出す件数: 代表の数 + たたんだ数 = 実際に入る数
    assert idx.last_total + idx.last_under == 3 and sum(d["under"] for d in shown) == 1
    rep = next(d for d in run({}, 100, 0) if d.get("same_in"))
    handy_search.Api.theme_add_search(api, "c", "外す", "", {"q": "ダークモード"}, excluded=[rep["doc_id"]])
    assert [len(t["clips"]) for t in th.themes("c") if t["name"] == "外す"] == [1]


def test_1文字と数字まじりの語は_文字の並びのとおりに当たる(tmp_path):
    idx, _ = _版(tmp_path, {"a.md": "# 甲\n\n第２５期予算の件。\n", "b.md": "# 乙\n\n本年第25期の印を押す。\n", "c.md": "# 丙\n\n第24期の修繕25件。\n"})
    find = lambda q: sorted(d["rel"] for d in idx.search(q, coll="c", fold=False))
    assert find("第25期") == ["a.md", "b.md"] and find("25期予算") == ["a.md"]
    assert find("印") == ["b.md"] and find("件") == ["a.md", "c.md"] and find("修繕25") == ["c.md"]
    assert find("修25") == [] and find("予25") == []


def test_リンク先のパスやURLは_検索にも抜き書きにも出ない(tmp_path):
    idx, _ = _版(tmp_path, {"a.md": "# 甲\n\n原本: [報告.pdf](<../理事会議事録/(旧)/報告.pdf>)\n\n[戦史](https://example.com/secretword) の話。\n"})
    assert not idx.search("理事会", coll="c") and not idx.search("secretword", coll="c")
    r = idx.search("戦史", coll="c")
    assert len(r) == 1 and "example.com" not in r[0]["snippet"] and "戦史" in r[0]["snippet"]


def test_階層で表示のときは_フォルダー名でも当たり_フォルダーの文書はたたまない(tmp_path):
    idx = _月違いの見本(tmp_path)
    assert idx.search("2025", coll="c") != [] and [d["title"] for d in idx.search("修繕", coll="c")] == ["修繕計画"]
    r = idx.search("入出金", coll="c", thread=True, tree=True)
    assert len(r) == 3 and not any(d.get("series") or d.get("same_in") for d in r)      # 月ごとの 3 件が、それぞれの場所に出る
    assert len(idx.search("入出金", coll="c", thread=True)) == 1                        # 平らな一覧では、まとめる
    assert len(idx.search("管理", coll="c")) == 3
    assert len(idx.search("管理", coll="c", tree=True)) == 4
    assert [d["title"] for d in idx.search("修繕 予定", coll="c", tree=True)] == ["修繕計画"]


def test_版5の索引は_対象を残して作り直せる(tmp_path):
    import sqlite3
    db = str(tmp_path / "i.db")
    hs_index.Index(db).close()
    c = sqlite3.connect(db)
    c.executescript("DROP TABLE fts; CREATE VIRTUAL TABLE fts USING fts5(heading, body, tokenize='unicode61'); UPDATE meta SET v='5' WHERE k='ver';")
    c.close()
    root = tmp_path / "d"
    root.mkdir()
    (root / "a.md").write_text("# 甲\n\n修繕の件。\n", encoding="utf-8")
    idx = hs_index.Index(db)
    idx.set_collection("c", [str(root)]); idx.update("c")
    assert len(idx.search("修繕", coll="c")) == 1 and len(idx.search("修繕", coll="c", tree=True)) == 1
    idx.close()
