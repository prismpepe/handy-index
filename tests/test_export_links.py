import hs_index
import hs_theme

MAIL = """# Re: 理事会の議事録

- **差出人**: A
- **日時**: 2026-01-01 10:00:00+09:00

議事録を送ります。詳しくは [公式の案内](https://example.com/議事録?a=1) を見てください。

| ファイル | 大きさ | 変換 |
|---|---|---|
| [議事録.pdf](<理事会の議事録_attachments/議事録(1).pdf>) | 131 KB | [議事録.pdf.md](<理事会の議事録_attachments/議事録(1).pdf.md>) |

![図](images/a.png)
"""


def test_抜き書きのローカルリンクは文字だけ_Webのリンクは残り_強調はURLに入らない(tmp_path):
    root = tmp_path / "d"
    root.mkdir()
    (root / "m.md").write_text(MAIL, encoding="utf-8")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [str(root)])
    idx.update("c")
    th = hs_theme.Themes(idx)
    th.add_clip("c", "t", "", "m.md", 1, words=["議事録"])
    for fmt in ("ai", "draft"):
        t = th.export("c", {"coll": True}, fmt, "none", mask={"on": False, "words": []}, clip="none")["text"]
        assert "_attachments" not in t and "images/a.png" not in t, (fmt, t)
        assert "(https://example.com/議事録?a=1)" in t, (fmt, t)
        assert "**議事録**" in t or fmt == "draft"
    assert hs_theme.Themes._emph("[x](<a/議事録.pdf>) 議事録", ["議事録"]) == "[x](<a/議事録.pdf>) **議事録**"
