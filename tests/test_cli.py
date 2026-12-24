"""コマンドライン検索（--search の JSON）の試験。"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hs_cli  # noqa: E402
from test_theme import setup  # noqa: E402


def run(idx, *argv):
    return hs_cli.run(idx, hs_cli.parser().parse_args(list(argv)))


def test_検索の結果が_JSON_になり_語のある文と出典のリンクが付く(tmp_path):
    idx, _ = setup(tmp_path)
    data, code = run(idx, "--search", "排水管", "--no-fold")
    assert code == 0 and data["collection"] == "c" and data["total"] == data["count"] == 2
    it = next(r for r in data["results"] if r["rel"] == "元.md")
    assert it["title"] == "洗浄のお知らせ" and it["date"].startswith("2026-01-01") and "yamada" in it["from"]
    assert any("**排水管**" in p for p in it["points"])                  # 検索した語のある文（語は太字）
    assert it["source"].startswith("file:///") and it["source"].endswith(".md")
    json.dumps(data, ensure_ascii=False)                                # JSON にできる


def test_引用の重複は_既定でたたみ_no_fold_で戻る(tmp_path):
    idx, _ = setup(tmp_path)
    folded, _ = run(idx, "--search", "排水管")
    assert folded["count"] == 1 and folded["results"][0]["quoted_in"][0]["rel"] == "返信.md"
    assert run(idx, "--search", "排水管", "--no-fold")[0]["count"] == 2


def test_絞り込みと_points_を出さない指定(tmp_path):
    idx, _ = setup(tmp_path)
    assert run(idx, "--search", "洗浄", "--sender", "鈴木", "--no-fold")[0]["count"] == 1
    d, _ = run(idx, "--search", "排水管", "--detail", "0", "--no-fold")
    assert all(r["points"] == [] for r in d["results"])
    assert run(idx, "--search", "排水管", "--limit", "1", "--no-fold")[0]["count"] == 1


def test_誤りは_error_と終了コード(tmp_path):
    idx, _ = setup(tmp_path)
    assert run(idx, "--search", "排水管", "--coll", "無い")[1] == 2
    d, code = run(idx, "--search=-管")                                  # 除外の語だけ
    assert code == 2 and "error" in d
    import hs_index
    d, code = run(hs_index.Index(":memory:"), "--search", "x")
    assert code == 1 and "登録したフォルダーがありません" in d["error"]
    assert run(idx, "--list-colls")[0]["collections"][0]["name"] == "c"


def test_main_は_out_にファイルを書き_索引は書き換えない(tmp_path):
    idx, _ = setup(tmp_path)
    out = str(tmp_path / "r.json")
    assert hs_cli.main(["x", "--search", "排水管", "--out", out], lambda: idx) == 0
    assert json.load(open(out, encoding="utf-8"))["count"] >= 1
    assert hs_cli.main(["x", "--bogus"], lambda: idx) == 2
