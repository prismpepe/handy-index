"""選定リスト（テーマ・抜粋・書き出し・伏せ字）の試験。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hs_index  # noqa: E402
import hs_theme  # noqa: E402
from test_core import put  # noqa: E402

LINE = "排水管の洗浄は来月の十日に実施する予定です"


def setup(tmp_path):
    root = str(tmp_path / "d")
    put(root, "元.md", "# 洗浄のお知らせ\n\n- **差出人**: 山田 太郎 (yamada@example.com)\n- **宛先**: 鈴木 (suzuki@example.com)\n- **日時**: 2026-01-01 10:00:00+09:00\n\n%s\n連絡は 03-1234-5678 まで。〒150-0001\n" % LINE)
    put(root, "返信.md", "# Re 洗浄のお知らせ\n\n- **差出人**: 鈴木 (suzuki@example.com)\n- **日時**: 2026-01-02 10:00:00+09:00\n\n了解です。\n\n> %s\n" % LINE)
    put(root, "記事.md", "# 修繕の記事\n\n## 費用\n\n足場の費用は 1,200 万円でした。詳しくは https://example.com/a/0123456789abcdef0123 を見てください。\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root])
    idx.update("c")
    return idx, hs_theme.Themes(idx)


def test_テーマに抜粋を足す_同じ場所は重ならない_複数のテーマに入れられる(tmp_path):
    idx, th = setup(tmp_path)
    tid, added = th.add_clip("c", "洗浄", "管理", "元.md", 1, "洗浄のお知らせ")
    assert added
    assert th.add_clip("c", "洗浄", "管理", "元.md", 1)[1] is False                  # 同じ場所は、足さない
    th.add_clip("c", "ほか", "", "元.md", 1)                                          # 別のテーマには入れられる
    ts = th.themes("c")
    assert [(t["category"], t["name"], len(t["clips"])) for t in ts] == [("", "ほか", 1), ("管理", "洗浄", 1)]
    assert ts[1]["clips"][0]["title"] == "洗浄のお知らせ" and not ts[1]["clips"][0]["missing"]
    th.rename_theme(tid, "排水管の洗浄")
    th.remove_clip(ts[0]["clips"][0]["id"])
    th.delete_theme(tid)
    assert [t["name"] for t in th.themes("c")] == ["ほか"]


def test_索引を作り直しても_選定リストは残る_文書が消えたら_missing(tmp_path):
    idx, th = setup(tmp_path)
    th.add_clip("c", "洗浄", "", "元.md", 1)
    th.add_clip("c", "洗浄", "", "返信.md", 1)
    idx.db.execute("UPDATE meta SET v='0' WHERE k='ver'"); idx.db.commit()
    th2 = hs_theme.Themes(idx)
    assert len(th2.themes("c")[0]["clips"]) == 2
    os.remove(str(tmp_path / "d" / "返信.md"))
    idx.update("c")
    assert [c["missing"] for c in th2.themes("c")[0]["clips"]] == [False, True]


def test_AI用の書き出し_引用の重複は1回だけ_上限で切って件数を言う(tmp_path):
    idx, th = setup(tmp_path)
    th.add_clip("c", "洗浄", "", "返信.md", 1)
    th.add_clip("c", "洗浄", "", "元.md", 1)
    r = th.export("c", {"coll": True}, "ai", "none", mask={"on": False, "words": []})
    assert r["count"] == 2 and r["text"].count(LINE) == 1                     # 元に 1 回。返信の引用は、省く
    assert r["text"].index("元.md") < r["text"].index("返信.md")             # 古い順
    small = th.export("c", {"coll": True}, "ai", "4000", mask={"on": False, "words": []})
    assert len(small["text"]) <= 4000
    # 上限を極端に小さくして、切り捨てを確かめる
    old = dict(hs_theme.SIZES); hs_theme.SIZES["4000"] = 300
    try:
        cut = th.export("c", {"coll": True}, "ai", "4000", mask={"on": False, "words": []}, split=False)
    finally:
        hs_theme.SIZES.update(old)
    assert cut["omitted"] >= 1 and "ほか %d 件は、文字数の上限のため、入っていません" % cut["omitted"] in cut["text"]


def test_原稿用の書き出し_引用と出典(tmp_path):
    idx, th = setup(tmp_path)
    th.add_clip("c", "費用", "ブログ", "記事.md", 5, "費用")
    r = th.export("c", {"theme": th.themes("c")[0]["id"]}, "draft", mask={"on": False, "words": []})
    assert "## ブログ › 費用" in r["text"] and "### 修繕の記事" in r["text"] and "> 足場の費用は" in r["text"] and "出典: [記事.md › 費用](<file:///" in r["text"]


def test_伏せ字_パターン_差出人_登録語_件数の報告(tmp_path):
    idx, th = setup(tmp_path)
    th.add_clip("c", "洗浄", "", "元.md", 1)
    th.add_clip("c", "洗浄", "", "返信.md", 1)
    th.add_clip("c", "費用", "", "記事.md", 5)
    r = th.export("c", {"coll": True}, "ai", "none", mask={"on": True, "words": [["足場", "［工事］"]]})
    t = r["text"]
    for raw in ("yamada@example.com", "suzuki@example.com", "03-1234-5678", "150-0001", "0123456789abcdef0123", "山田 太郎", "足場"):
        assert raw not in t, raw
    assert "差出人 A" in t and "差出人 B" in t and "［工事］" in t
    rep = r["report"]
    assert rep["メールアドレス"] >= 1 and rep["電話番号"] == 1 and rep["郵便番号"] == 1 and rep["URL"] == 1 and rep["登録した語"] >= 1
    assert "登録した語だけ" in r["warning"]
    off = th.export("c", {"coll": True}, "ai", "none", mask={"on": False, "words": []})
    assert "yamada@example.com" in off["text"] and off["report"] == {} and off["warning"] == ""


def test_用途ごとの伏せ字の設定を覚える(tmp_path):
    idx, th = setup(tmp_path)
    assert th.get_mask("c") == {"on": False, "words": []}
    th.set_mask("c", True, [["山田", "Aさん"], ["", "x"]])
    assert th.get_mask("c") == {"on": True, "words": [["山田", "Aさん"]]}


def test_AI用の書き出し_入りきらない分は_捨てずにパートに分ける_1か所の長さも選べる(tmp_path):
    root = str(tmp_path / "d")
    for i in range(6):
        put(root, "m%d.md" % i, "# 件名%d\n\n- **差出人**: A\n- **日時**: 2026-01-0%d 10:00:00+09:00\n\n%s\n" % (i, i + 1, ("段落%dの文です。" % i) * 60))
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    th = hs_theme.Themes(idx)
    for i in range(6):
        th.add_clip("c", "t", "", "m%d.md" % i, 1)
    nomask = {"on": False, "words": []}
    old = dict(hs_theme.SIZES); hs_theme.SIZES["4000"] = 1500
    try:
        r = th.export("c", {"coll": True}, "ai", "4000", mask=nomask, clip="800", split=True)
    finally:
        hs_theme.SIZES.update(old)
    assert len(r["parts"]) > 1 and r["count"] == 6 and r["omitted"] == 0                         # 全部が、どれかのパートに入る
    assert all("件名%d" % i in "".join(r["parts"]) for i in range(6))
    assert "（パート 1 / %d）" % len(r["parts"]) in r["parts"][0] and "## t" in r["parts"][1]       # 続きのパートにも、テーマの見出しが付く
    short = th.export("c", {"coll": True}, "ai", "none", mask=nomask, clip="300")
    full = th.export("c", {"coll": True}, "ai", "none", mask=nomask, clip="none")
    assert len(short["text"]) < len(full["text"]) and "…（ほかの内容は、出典で）" in short["text"] and len(short["parts"]) == 1


def test_まとめて足す(tmp_path):
    idx, th = setup(tmp_path)
    assert th.add_clips("c", "t", "", [("元.md", 1, ""), ("返信.md", 1, ""), ("元.md", 1, "")]) == (2, 1)


def test_要点は_先頭の切り捨てではなく_検索した語のある文_語は強調_出典にリンク(tmp_path):
    root = str(tmp_path / "d")
    put(root, "m.md", "# 件名\n\n- **差出人**: A\n- **日時**: 2026-01-01 10:00:00+09:00\n\nお世話になっております。\n" + "関係のない話です。" * 40 +
        "\n排水管の洗浄は十日に行います。\nよろしくお願いします。\n\n--\n署名の会社名\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    th = hs_theme.Themes(idx)
    th.add_clip("c", "t", "", "m.md", 1, words=["排水管"])
    r = th.export("c", {"coll": True}, "ai", "none", mask={"on": False, "words": []}, clip="300")
    t = r["text"]
    assert "**排水管**の洗浄は十日に行います。" in t and "関係のない話" not in t            # 語のある文だけ。先頭の挨拶や、関係のない文は入らない
    assert "署名の会社名" not in t and "**出典**: [m.md](<file:///" in t
    li = th.export("c", {"coll": True}, "ai", "none", mask={"on": False, "words": []}, clip="list")["text"]
    assert "**件名**" in li and "出典: [m.md](<file:///" in li
    masked = th.export("c", {"coll": True}, "ai", "none", mask={"on": True, "words": []}, clip="300")["text"]
    assert "file:///" not in masked and "C:/Users" not in masked                          # 伏せるときは、利用者名の入るパスを出さない


def test_空のテーマを作る_抜粋を移す_コピーする(tmp_path):
    idx, th = setup(tmp_path)
    a = th.create_theme("c", "A", "x")
    assert th.create_theme("c", "A", "x") == a                                         # 同じものは、同じ id
    b = th.create_theme("c", "B")
    th.add_clip("c", "A", "x", "元.md", 1); th.add_clip("c", "A", "x", "返信.md", 1)
    ids = [c["id"] for c in next(t for t in th.themes("c") if t["id"] == a)["clips"]]
    assert th.move_clips(ids[:1], b) == 1
    assert th.move_clips(ids[1:], b, copy=True) == 1
    ts = {t["id"]: len(t["clips"]) for t in th.themes("c")}
    assert ts == {a: 1, b: 2}
    assert th.move_clips(ids[1:], b, copy=True) == 0                                    # 重ならない


def test_書き出しは_Markdownの構造を守る_見出し_目次_平らな箇条書き_リンク(tmp_path):
    root = str(tmp_path / "d")
    put(root, "a (1).md", "# 議案\n\n- **差出人**: A\n- **日時**: 2026-01-01 10:00:00+09:00\n\n- 排水管の洗浄を行う。\n  - ・業者の比較（相見積もり）\n1. 排水管の費用は 1.5 倍です。\n> 引用の排水管の話です。\n")
    put(root, "b.md", "# 別件\n\n- **差出人**: B\n- **日時**: 2026-01-02 10:00:00+09:00\n\n排水管の件です。\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    th = hs_theme.Themes(idx)
    for rel in ("a (1).md", "b.md"):
        th.add_clip("c", "t", "管理", rel, 1, words=["排水管"])
    t = th.export("c", {"coll": True}, "ai", "none", mask={"on": False, "words": []}, clip="800")["text"]
    assert t.startswith("# 文書目録") and "## 目次\n\n1. [議案（2026-01-01）](#clip-1)\n2. [別件（2026-01-02）](#clip-2)\n" in t
    assert "## 管理 › t（2 件）" in t and '### <a id="clip-1"></a>[1] 議案' in t and '### <a id="clip-2"></a>[2] 別件' in t            # 1 件ごとに、見出し
    assert "- - " not in t and "- ・" not in t and "- 1. " not in t and "- > " not in t           # 元の記号を、重ねない（入れ子にしない）
    assert "費用は 1.5 倍" in t                                                                   # 数字の小数点は、箇条書きの番号と、取り違えない
    assert "](<file:///" in t and "a (1).md" in t and t.count("**出典**: [") == 2               # 括弧つきの名前でも、リンクになる
    li = th.export("c", {"coll": True}, "ai", "none", mask={"on": False, "words": []}, clip="list")["text"]
    assert "\n1. **議案**" in li and "\n2. **別件**" in li


def test_添付の日付と差出人は_親のメールのものを使う(tmp_path):
    root = str(tmp_path / "d")
    put(root, "m.md", "# 議案のお知らせ\n\n- **差出人**: 山田\n- **日時**: 2026-01-05 10:00:00+09:00\n\n本文です。\n")
    put(root, "m_attachments/議案.pdf.md", "# 議案\n\n排水管の費用は 100 万円です。\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    th = hs_theme.Themes(idx)
    th.add_clip("c", "t", "", "m_attachments/議案.pdf.md", 1, words=["排水管"])
    c = th.themes("c")[0]["clips"][0]
    assert c["date"].startswith("2026-01-05")
    t = th.export("c", {"coll": True}, "ai", "none", mask={"on": False, "words": []})["text"]
    assert "日付: 2026-01-05" in t and "差出人: 山田" in t


def test_目次の項目と見出しの目印が_1対1でつながる_パートを分けても(tmp_path):
    import re
    root = str(tmp_path / "d")
    for i in range(6):
        put(root, "m%d.md" % i, "# 件名%d\n\n- **差出人**: A\n- **日時**: 2026-01-0%d 10:00:00+09:00\n\n%s\n" % (i, i + 1, ("段落%dの文です。" % i) * 60))
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    th = hs_theme.Themes(idx)
    for i in range(6):
        th.add_clip("c", "t", "", "m%d.md" % i, 1)
    old = dict(hs_theme.SIZES); hs_theme.SIZES["4000"] = 1500
    try:
        r = th.export("c", {"coll": True}, "ai", "4000", mask={"on": False, "words": []}, clip="800", split=True)
    finally:
        hs_theme.SIZES.update(old)
    assert len(r["parts"]) > 1
    all_ids = []
    for part in r["parts"]:
        links = re.findall(r"\]\(#(clip-\d+)\)", part)
        ids = re.findall(r'<a id="(clip-\d+)"></a>', part)
        assert links and links == ids                         # そのパートの目次の項目と、見出しの目印が、同じ順で対応する
        all_ids += ids
    assert len(all_ids) == len(set(all_ids)) == 6             # 全体で、重ならない


def test_書き出しの並びは_日付順_文書名順_追加した順を選べる_文書名は数の大きさで比べる(tmp_path):
    root = str(tmp_path / "d")
    # ファイルの日付は、発行の順とは逆（第10回が、いちばん古い）
    for n, day in ((10, "2026-01-01"), (2, "2026-03-01"), (1, "2026-02-01")):
        put(root, "第%d回議事録.md" % n, "<!-- Handy Convert 出典\nsource: x\nconverted: %sT00:00:00\n-->\n# 議事録\n\n報告 %d の本文です。\n" % (day, n))
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    th = hs_theme.Themes(idx)
    for n in (2, 10, 1):                                                       # 追加した順は、2 → 10 → 1
        th.add_clip("c", "議事録", "", "第%d回議事録.md" % n, 1, "議事録")
    mk = {"on": False, "words": []}

    def order(o):
        t = th.export("c", {"coll": True}, "ai", "none", mask=mk, clip="list", order=o)["text"]
        return [int(m) for m in dict.fromkeys(__import__("re").findall(r"第(\d+)回議事録", t))]      # 出てきた順（重複は除く）
    assert order("name") == [1, 2, 10]                                         # 文書名の順。数字は、数の大きさ（10 が 2 より後）
    assert order("added") == [2, 10, 1]
    assert hs_theme.name_key("a/第2回.md") < hs_theme.name_key("a/第10回.md") and hs_theme.name_key("Ａ１.md") == hs_theme.name_key("a1.md")


def test_名前が変わった文書の抜粋を_名前が同じ文書へ付け替える_決められないものは触らない(tmp_path):
    root = str(tmp_path / "d")
    put(root, "【話】補正 ( 2026-06-23 更新 ) - blog.md", "# 補正\n\n## 手順\n\n本文です。\n")
    put(root, "【話】新しい酒 - blog.md", "# 新しい酒\n\n本文です。\n")
    put(root, "重複 - a.md", "# 重複\n\n本文\n")
    put(root, "重複 - b.md", "# 重複\n\n本文\n")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [root]); idx.update("c")
    th = hs_theme.Themes(idx)
    th.add_clip("c", "記事", "", "【話】補正.md", 1, "補正")                 # 作り直す前の名前（かっこ・サイト名なし）
    th.add_clip("c", "記事", "", "【話】新しい酒.md", 1, "新しい酒")
    th.add_clip("c", "記事", "", "重複.md", 1, "重複")                      # 同じ名前の文書が 2 つ（決められない）
    th.add_clip("c", "記事", "", "消えた.md", 1, "x")
    r = th.relink("c")
    assert r == {"relinked": 2, "merged": 0, "ambiguous": 1, "notfound": 1}
    got = {c["rel"]: c["missing"] for c in th.themes("c")[0]["clips"]}
    assert got["【話】補正 ( 2026-06-23 更新 ) - blog.md"] is False and got["【話】新しい酒 - blog.md"] is False
    assert got["重複.md"] is True and got["消えた.md"] is True                 # 触らない
    assert th.relink("c")["relinked"] == 0                                    # 2 回目は、何もしない
    assert hs_theme.stem_key("【話】補正 ( 2026-06-23 更新 ) - pepe’s blog.md") == hs_theme.stem_key("【話】補正.md")


def test_選定リストの規模を数え_対象のまとめだけを消せる(tmp_path):
    idx, th = setup(tmp_path)
    th.add_clip("c", "洗浄", "", "元.md", 1)
    th.add_clip("c", "洗浄", "", "返信.md", 1)
    th.add_clip("c", "ほか", "", "元.md", 1)
    assert th.summary("c") == {"themes": 2, "clips": 3}
    th.add_clip("d", "別", "", "x.md", 1)
    th.drop_coll("c")
    assert th.summary("c") == {"themes": 0, "clips": 0} and th.summary("d") == {"themes": 1, "clips": 1}      # 別の対象の選定リストは、残る


def test_対象を外すと_選定リストも消え_足し直しても_古い抜粋が戻らない(tmp_path):
    import handy_search
    idx, th = setup(tmp_path)
    th.add_clip("c", "洗浄", "", "元.md", 1)
    import types
    api = types.SimpleNamespace(idx=idx, th=th)
    assert handy_search.Api.collection_themes(api, "c") == {"themes": 1, "clips": 1}
    handy_search.Api.remove_collection(api, "c")
    idx.set_collection("c", [str(tmp_path / "d")]); idx.update("c")                      # 同じ名前で、足し直す
    assert th.themes("c") == []                                                         # 古い抜粋は、戻らない


def test_すべて消す_消して作り直す(tmp_path):
    import types
    import handy_search
    idx, th = setup(tmp_path)
    idx.set_collection("d", [str(tmp_path / "d")]); idx.update("d")
    th.add_clip("c", "洗浄", "", "元.md", 1)
    th.add_clip("d", "別", "", "元.md", 1)
    api = types.SimpleNamespace(idx=idx, th=th, _upd={"running": False})
    handy_search.Api.reset_all(api)
    assert idx.collections() == {} and th.summary("c")["themes"] == 0 and th.summary("d")["themes"] == 0


def test_対象を外すと_索引_まとめ_伏せ字の設定_作り終えた印まで_残らない(tmp_path):
    import types
    import handy_search
    idx, th = setup(tmp_path)
    th.add_clip("c", "洗浄", "", "元.md", 1)
    th.set_mask("c", True, [("山田", "［氏名］")])
    idx.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('built:c', '1')"); idx.db.commit()
    handy_search.Api.remove_collection(types.SimpleNamespace(idx=idx, th=th), "c")
    keys = [r[0] for r in idx.db.execute("SELECT k FROM meta")]
    assert "built:c" not in keys and "mask:c" not in keys
    assert idx.db.execute("SELECT COUNT(*) FROM docs WHERE coll='c'").fetchone()[0] == 0 and th.summary("c")["themes"] == 0
