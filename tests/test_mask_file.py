import types

import pytest

import handy_search
import hs_index
import hs_theme


def setup(tmp_path):
    root = tmp_path / "d"
    root.mkdir()
    (root / "a.md").write_text("# 案内\n\n山田太郎さんと鈴木さんの件です。\n", encoding="utf-8")
    idx = hs_index.Index(":memory:")
    idx.set_collection("c", [str(root)])
    idx.update("c")
    th = hs_theme.Themes(idx)
    th.add_clip("c", "t1", "建物", "a.md", 1)
    return idx, th


def test_語のファイルを読む_見出しと箇条書きの印_全角の等号_cp932(tmp_path):
    p = tmp_path / "w.md"
    p.write_text("# 見出し\n\n- 山田太郎=Aさん\n○○マンション＝当マンション\n鈴木\n", encoding="utf-8")
    assert hs_theme.read_words(str(p)) == [("山田太郎", "Aさん"), ("○○マンション", "当マンション"), ("鈴木", "［伏せ字］")]
    q = tmp_path / "w.txt"
    q.write_bytes("山田=Aさん\r\n".encode("cp932"))
    assert hs_theme.read_words(str(q)) == [("山田", "Aさん")]


def test_書き出すたびにファイルを読み_読めなければ書き出さない(tmp_path):
    idx, th = setup(tmp_path)
    w = tmp_path / "w.txt"
    w.write_text("山田太郎=Aさん\n", encoding="utf-8")
    th.set_mask("c", True, file=str(w))
    t = th.export("c", {"coll": True}, "ai", "none", clip="none")["text"]
    assert "Aさん" in t and "山田太郎" not in t
    w.write_text("鈴木=Bさん\n", encoding="utf-8")            # ファイルを直すと、次の書き出しに効く
    t = th.export("c", {"coll": True}, "ai", "none", clip="none")["text"]
    assert "Bさん" in t and "山田太郎" in t
    w.unlink()
    api = types.SimpleNamespace(th=th)
    r = handy_search.Api.theme_export(api, "c", {"coll": True}, "ai", "none", {"on": True})
    assert "読めません" in r["error"] and "text" not in r


def test_すべてのテーマを消しても伏せ字の設定は残り_対象を外すと消える(tmp_path):
    idx, th = setup(tmp_path)
    th.set_mask("c", True, [("山田", "A")], file="x.txt")
    handy_search.Api.wipe_themes(types.SimpleNamespace(th=th), "c")
    assert th.summary("c")["themes"] == 0 and th.get_mask("c")["file"] == "x.txt"
    th.drop_coll("c")
    assert th.get_mask("c") == {"on": False, "words": []}


def test_カテゴリーの名前を変える_消す(tmp_path):
    idx, th = setup(tmp_path)
    th.add_clip("c", "t1", "お金", "a.md", 1)
    th.add_clip("c", "t2", "建物", "a.md", 1)
    with pytest.raises(ValueError):
        th.rename_category("c", "建物", "お金")            # 同じ名前のテーマがある
    th.rename_category("c", "建物", "設備")
    assert sorted({t["category"] for t in th.themes("c")}) == ["お金", "設備"]
    assert th.delete_category("c", "設備") == 2
    assert [t["category"] for t in th.themes("c")] == ["お金"]


def test_以前に入力した語は_ファイルを選んでも_消すまで使う(tmp_path):
    idx, th = setup(tmp_path)
    w = tmp_path / "w.txt"
    w.write_text("山田太郎=Aさん\n", encoding="utf-8")
    th.set_mask("c", True, [("鈴木", "Bさん")], file=str(w))
    t = th.export("c", {"coll": True}, "ai", "none", clip="none")["text"]
    assert "Aさん" in t and "Bさん" in t and "鈴木" not in t
    handy_search.Api.mask_forget(types.SimpleNamespace(th=th, mask_info=lambda c: {}), "c")
    assert th.get_mask("c") == {"on": True, "words": [], "file": str(w)}
