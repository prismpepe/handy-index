"""テーマ（抜粋・書き出し・伏せ字）の試験。"""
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


def test_索引を作り直しても_テーマは残る_文書が消えたら_missing(tmp_path):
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


def _app(tmp_path, files):
    import handy_search
    root = str(tmp_path / "d")
    for name, text in files.items():
        put(root, name, text)
    idx = hs_index.Index(":memory:")
    api = handy_search.Api(idx)
    api.add_collection("c", [root])
    idx.update("c")
    return root, idx, api


def _wait(api):
    import time
    for _ in range(200):
        if not api.poll_update()["running"]:
            return
        time.sleep(0.02)
    raise AssertionError("更新が終わらない")


BODY = "# 題\n\n前置き\n\n## 費用\n\n足場の費用の話\n\n## 日程\n\n工事の日程の話\n"


def _clip_on(api, heading, rel="a.md"):
    line = api.idx.db.execute("SELECT s.line FROM sec s JOIN docs d ON d.id=s.doc_id WHERE d.rel=? AND s.heading=?", (rel, heading)).fetchone()[0]
    api.th.add_clip("c", "t", "", rel, line, heading)


def _clips(api):
    return api.th.themes("c")[0]["clips"]


def test_行がずれても同じ区画を指す_影響は更新の前に分かり_承知するまで索引は変えない(tmp_path):
    root, idx, api = _app(tmp_path, {"a.md": BODY})
    _clip_on(api, "日程")
    put(root, "a.md", BODY.replace("前置き", "前置き\n\n追記1\n\n追記2\n\n追記3"))
    r = api.update_index("c")
    assert len(r["impact"]["moved"]) == 1 and r["impact"]["lost"] == []
    assert "追記1" not in api.th._db_sections("c", "a.md")[0][2]              # 索引は、まだ前のまま
    assert api.update_index("c", True) == {"ok": True}
    _wait(api)
    k = _clips(api)[0]
    assert not k["missing"] and "工事の日程の話" in k["snippet"]
    assert api.check("c")["impact"] is False


def test_テーマに影響しない変化は_確認なしで更新する(tmp_path):
    root, idx, api = _app(tmp_path, {"a.md": BODY})
    _clip_on(api, "日程")
    put(root, "b.md", "# 別\n\n本文\n")
    assert api.update_index("c") == {"ok": True}
    _wait(api)
    assert idx.stats("c")["docs"] == 2


def test_元の場所がなくなる項目は_残すか取り除くかを選べる_残した項目は二度と知らせず_目録には入れない(tmp_path):
    root, idx, api = _app(tmp_path, {"a.md": BODY, "b.md": "# 別\n\n本文\n"})
    _clip_on(api, "費用")
    _clip_on(api, "日程")
    put(root, "a.md", BODY.replace("## 費用", "## お金").replace("足場の費用の話", "別の話"))
    imp = api.update_index("c")["impact"]
    assert [x["heading"] for x in imp["lost"]] == ["費用"]
    api.update_index("c", True)
    _wait(api)
    assert sorted(c["missing"] for c in _clips(api)) == [False, True]          # 残す（消さない）
    assert api.check("c")["impact"] is False
    out = api.th.export("c", {"coll": True}, "ai", "none", mask={"on": False, "words": []})
    assert out["lost"] == 1 and "1 か所は、元の場所がないため" in out["text"] and "別の話" not in out["text"]
    os.remove(os.path.join(root, "a.md"))
    imp = api.update_index("c")["impact"]
    api.update_index("c", True, [x["id"] for x in imp["lost"]])              # 取り除く
    _wait(api)
    assert [c["heading"] for c in _clips(api)] == ["費用"]                      # 前から「元の文書なし」の項目は残る


def test_名前が変わった文書は付け直し_候補が複数なら付け直さない(tmp_path):
    root, idx, api = _app(tmp_path, {"補正.md": "# 補正\n\n本文です。\n", "重複.md": "# 重複\n\n本文\n"})
    api.th.add_clip("c", "t", "", "補正.md", 1, "補正")
    api.th.add_clip("c", "t", "", "重複.md", 1, "重複")
    os.rename(os.path.join(root, "補正.md"), os.path.join(root, "補正 ( 2026-06-23 更新 ) - blog.md"))
    os.remove(os.path.join(root, "重複.md"))
    put(root, "重複 - a.md", "# 重複\n\n本文\n")
    put(root, "重複 - b.md", "# 重複\n\n本文\n")
    imp = api.update_index("c")["impact"]
    assert len(imp["moved"]) == 1 and len(imp["lost"]) == 1
    api.update_index("c", True)
    _wait(api)
    got = {c["rel"]: c["missing"] for c in _clips(api)}
    assert got == {"補正 ( 2026-06-23 更新 ) - blog.md": False, "重複.md": True}


def test_フォルダーを開けない間は何も消さない_場所を指定し直すとテーマを引き継ぐ(tmp_path):
    root, idx, api = _app(tmp_path, {"a.md": BODY})
    _clip_on(api, "日程")
    moved = root + "_moved"
    os.rename(root, moved)
    assert idx.update("c")["unavailable"] and idx.stats("c")["docs"] == 1
    assert "error" in api.update_index("c") and "error" in api.reset_collection("c", True)
    assert api.get_state()["collections"][0]["unavailable"] is True
    assert idx.stats("c")["docs"] == 1 and api.th.summary("c")["clips"] == 1
    other = tmp_path / "other"
    other.mkdir()
    assert "confirm" in api.relocate("c", str(other))
    assert idx.collections()["c"] == [root]
    assert api.relocate("c", moved) == {"ok": True}
    assert api.update_index("c") == {"ok": True}
    _wait(api)
    assert not _clips(api)[0]["missing"]
    assert api.remove_collection("c")["ok"]


def test_索引を作り直してもテーマは残り_指定したときだけ消える(tmp_path):
    root, idx, api = _app(tmp_path, {"a.md": BODY})
    _clip_on(api, "日程")
    assert api.reset_collection("c") == {"ok": True}
    _wait(api)
    assert idx.stats("c")["docs"] == 1 and not _clips(api)[0]["missing"]
    api.reset_collection("c", True)
    _wait(api)
    assert api.th.summary("c")["themes"] == 0 and idx.stats("c")["docs"] == 1


def test_起動時の自動更新は_テーマに影響があれば待つ(tmp_path):
    root, idx, api = _app(tmp_path, {"a.md": BODY})
    idx.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('built:c', '1')")
    _clip_on(api, "日程")
    os.remove(os.path.join(root, "a.md"))
    assert api.auto_update() == {"started": True}
    _wait(api)
    assert idx.stats("c")["docs"] == 1 and api.get_state()["collections"][0]["pending"] is True


def test_以前の版で足した項目も_行がずれたら見出しで追う(tmp_path):
    root, idx, api = _app(tmp_path, {"a.md": BODY})
    _clip_on(api, "日程")
    idx.db.execute("UPDATE clips SET anchor=NULL")                             # v0.1.0 で足した項目には、目印が無い
    put(root, "a.md", BODY.replace("前置き", "前置き\n\n追記1\n\n追記2"))
    assert len(api.update_index("c")["impact"]["moved"]) == 1
    api.update_index("c", True)
    _wait(api)
    assert "工事の日程の話" in _clips(api)[0]["snippet"]


def test_言葉を入れずに探して入れた項目は_変化が無ければ影響にならない(tmp_path):
    root, idx, api = _app(tmp_path, {"a.md": BODY, "b.md": "本文だけ\n\n## 章\n\n中身\n", "空.md": ""})
    assert api.theme_add_search("c", "全部", "", {"q": "", "main": True, "attach": True})["added"] == 3
    assert api.check("c")["impact"] is False
    idx.db.execute("UPDATE clips SET anchor=NULL")                             # v0.1.0 で足した項目
    assert api.check("c")["impact"] is False
    put(root, "a.md", BODY.replace("# 題", "# 新しい題"))                        # 題が変わっても、文書全体を指す項目はそのまま
    assert api.update_index("c") == {"ok": True}
    _wait(api)
    assert [c["missing"] for c in _clips(api)] == [False, False, False]


def test_誤って元の文書なしになった項目は_次の更新で戻る(tmp_path):
    root, idx, api = _app(tmp_path, {"a.md": BODY})
    api.theme_add_search("c", "全部", "", {"q": "", "main": True, "attach": True})
    idx.db.execute("UPDATE clips SET lost=1, line=-id, anchor=NULL")           # 直す前の版で「更新する」を押した状態
    assert api.update_index("c") == {"ok": True}
    _wait(api)
    assert [c["missing"] for c in _clips(api)] == [False]


def test_同じ文書の箇所は_1件にまとめて数え_目録でも1件にする(tmp_path):
    root, idx, api = _app(tmp_path, {"a.md": BODY})
    _clip_on(api, "費用")
    _clip_on(api, "日程")
    assert api.th.summary("c") == {"themes": 1, "clips": 1}
    out = api.th.export("c", {"coll": True}, "ai", "none", mask={"on": False, "words": []})
    text = out["text"]
    assert out["count"] == 1 and "（1 件）" in text and text.count("\n### ") == 1
    assert "**要点**（費用）" in text and "**要点**（日程）" in text and text.index("足場") < text.index("工事")
    assert api.th.export("c", {"coll": True}, "draft", mask={"on": False, "words": []})["text"].count("出典:") == 1
    # 上限で分かれるときは、続きの見出しを付けて、捨てない
    old = dict(hs_theme.SIZES); hs_theme.SIZES["4000"] = len(text) - 20
    try:
        cut = api.th.export("c", {"coll": True}, "ai", "4000", mask={"on": False, "words": []})
    finally:
        hs_theme.SIZES.update(old)
    assert len(cut["parts"]) == 2 and "（続き）" in cut["parts"][1] and "工事の日程の話" in cut["parts"][1] and cut["count"] == 1


def test_テーマの規模を数え_対象のまとめだけを消せる(tmp_path):
    idx, th = setup(tmp_path)
    th.add_clip("c", "洗浄", "", "元.md", 1)
    th.add_clip("c", "洗浄", "", "返信.md", 1)
    th.add_clip("c", "ほか", "", "元.md", 1)
    assert th.summary("c") == {"themes": 2, "clips": 3}
    th.add_clip("d", "別", "", "x.md", 1)
    th.drop_coll("c")
    assert th.summary("c") == {"themes": 0, "clips": 0} and th.summary("d") == {"themes": 1, "clips": 1}      # 別の対象のテーマは、残る


def test_対象を外すと_テーマも消え_足し直しても_古い抜粋が戻らない(tmp_path):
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
