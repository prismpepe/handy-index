import os
import re
from urllib.parse import unquote

import hs_index
import hs_theme

MAIL = """# Re: 理事会の議事録

- **差出人**: A
- **日時**: 2026-01-01 10:00:00+09:00

議事録を送ります。詳しくは [公式の案内](https://example.com/議事録?a=1) を見てください。

| ファイル | 大きさ | 変換 |
|---|---|---|
| [議事録.pdf](<理事会の　議事録_attachments/議事録　(1).pdf>) | 131 KB | [議事録.pdf.md](<理事会の　議事録_attachments/議事録　(1).pdf.md>) |

![図](images/a.png)
"""


def test_抜き書きの相対リンクは開けるリンクに書き換える_伏せるときは文字だけ(tmp_path):
    root = tmp_path / "d"
    att = root / "理事会の　議事録_attachments"
    att.mkdir(parents=True)
    (att / "議事録　(1).pdf").write_bytes(b"x")
    (att / "議事録　(1).pdf.md").write_text("# 添付\n\n本文\n", encoding="utf-8")
    (root / "m.md").write_text(MAIL, encoding="utf-8")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [str(root)])
    idx.update("c")
    th = hs_theme.Themes(idx)
    th.add_clip("c", "t", "", "m.md", 1, words=["KB"])   # 語が添付の表にだけある（実際の目録で、表の行が出る場合）
    th.add_clip("c", "t2", "", "m.md", 1, words=["議事録"])
    for fmt in ("ai", "draft"):
        t = th.export("c", {"coll": True}, fmt, "none", mask={"on": False, "words": []}, clip="none")["text"]
        links = re.findall(r"\]\(<([^>]*)>\)", t)
        files = [unquote(l[8:]) for l in links if l.startswith("file:///")]
        assert any(f.endswith("議事録　(1).pdf") for f in files) and all(os.path.isfile(f) for f in files), (fmt, t)
        assert not [l for l in links if not l.startswith(("file:///", "http"))], (fmt, t)      # 相対リンクは残らない
        assert "images/a.png" not in t                                                        # 行き先の無いものは、文字だけ
        assert "https://example.com/" in t          # t2（本文の語）の抜き書き
    t = th.export("c", {"coll": True}, "ai", "none", mask={"on": True, "words": []}, clip="none")["text"]
    assert "_attachments" not in t and "file:///" not in t
    assert hs_theme.Themes._emph("[x](<a/議事録.pdf>) 議事録", ["議事録"]) == "[x](<a/議事録.pdf>) **議事録**"
