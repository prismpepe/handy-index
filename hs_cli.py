"""コマンドライン検索（画面を出さずに、検索の結果を JSON で返す）。

    HandyIndex.exe --search 語 [--coll 名前] [--limit 50] [--detail 300] [--out 結果.json]

別のアプリ・AI・スクリプトから使うためのもの。1 件の形は、「文書目録」の書き出し（AI に渡す形）と同じ考え方で、
検索した語のある文を「points」に抜き出し、出典を file:/// のリンクで付ける。索引は読むだけで、何も書き換えない
（索引が無い・登録が無いときは、そう答える）。
"""
import argparse
import json
import re
import sys

import hs_query
import hs_theme

DETAIL = {"0": 0, "300": 300, "800": 800, "1500": 1500, "none": None}


def parser():
    p = argparse.ArgumentParser(prog="HandyIndex.exe", add_help=False, allow_abbrev=False)
    p.add_argument("--search", metavar="語")
    p.add_argument("--list-colls", action="store_true")
    p.add_argument("--coll")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--detail", default="300", choices=list(DETAIL))
    p.add_argument("--kind", action="append", default=[])
    p.add_argument("--from", dest="date_from")
    p.add_argument("--to", dest="date_to")
    p.add_argument("--sender")
    p.add_argument("--place")
    p.add_argument("--order", default="relevance", choices=["relevance", "newest", "oldest"])
    p.add_argument("--regex", action="store_true")
    p.add_argument("--case", action="store_true")
    p.add_argument("--no-fold", action="store_true")
    p.add_argument("--thread", action="store_true")
    p.add_argument("--strict-names", action="store_true")
    p.add_argument("--attach", choices=["both", "main", "attach"], default="both")
    p.add_argument("--unsearchable", action="store_true")
    p.add_argument("--out")
    p.add_argument("-h", "--help", action="store_true")
    return p


def wants_cli(argv):
    return any(a in ("--search", "--list-colls", "--help", "-h") for a in argv[1:])


def _item(th, coll, d, words, detail):
    c = {"rel": d["rel"], "line": d["line"], "heading": d.get("heading") or "", "note": "", "words": json.dumps(words, ensure_ascii=False)}
    cd = th._clip_data(coll, c)
    pts = []
    if detail != 0:
        lines, _more = th._excerpt(cd, set(), detail)
        pts = [th._clean(u) for u in lines if th._clean(u)]
    it = {"title": cd["title"], "kind": cd["kind"], "date": (cd["date"] or "")[:19], "from": cd["from"], "rel": d["rel"],
          "heading": cd["heading"], "line": d["line"], "path": cd["path"],
          "folder": (d.get("origin") or {}).get("container") if (d.get("origin") or {}).get("via") == "フォルダー" else None,
          "source": th._url(cd["path"]) if cd["path"] else "", "points": pts}
    if d.get("quoted_in"):
        it["quoted_in"] = [{"title": x["title"], "rel": x["rel"], "date": (x["date"] or "")[:19]} for x in d["quoted_in"]]
    if d.get("same_in"):
        it["same_in"] = [{"title": x["title"], "rel": x["rel"], "date": (x["date"] or "")[:19]} for x in d["same_in"]]
    if d.get("series"):
        it["series"] = [{"title": x["title"], "rel": x["rel"], "date": (x["date"] or "")[:19], "folder": (x["origin"].get("container") if x["origin"].get("via") == "フォルダー" else None)} for x in d["series"]]
    if d.get("thread"):
        it["thread"] = [{"title": x["title"], "rel": x["rel"], "date": (x["date"] or "")[:19]} for x in d["thread"]]
    return it


def run(idx, a):
    """a: parser().parse_args() の結果。(JSON にする辞書, 終了コード)。"""
    colls = idx.collections()
    if a.list_colls:
        return {"collections": [{"name": n, "roots": r} for n, r in colls.items()]}, 0
    if not colls:
        return {"error": "登録したフォルダーがありません。Handy Index の画面で、フォルダーを登録してください。"}, 1
    coll = a.coll or (next(iter(colls)) if len(colls) == 1 else None)
    if coll is None:
        return {"error": "登録フォルダーが複数あります。--coll で選んでください。", "collections": list(colls)}, 2
    if coll not in colls:
        return {"error": "登録フォルダー「%s」がありません。" % coll, "collections": list(colls)}, 2
    q = a.search or ""
    scope = None if a.attach == "both" else a.attach
    try:
        results = idx.search(q, coll=coll, kinds=a.kind or None, date_from=a.date_from, date_to=a.date_to, sender=a.sender, place=a.place, scope=scope,
                             unsearchable_only=a.unsearchable, order=a.order, limit=max(1, a.limit), offset=max(0, a.offset), regex=a.regex,
                             case=a.case, fold=not a.no_fold, thread=a.thread, loose=not a.strict_names)
    except hs_query.QueryError as e:
        return {"error": str(e)}, 2
    words = [] if (a.regex or not q) else hs_query.parse(q)[1]
    th = hs_theme.Themes(idx)
    return {"tool": "Handy Index", "query": q, "collection": coll, "total": idx.last_total, "offset": max(0, a.offset),
            "count": len(results), "folded": getattr(idx, "last_folded", 0), "versions": getattr(idx, "last_versions", 0), "threaded": getattr(idx, "last_threaded", 0), "series": getattr(idx, "last_series", 0),
            "results": [_item(th, coll, d, words, DETAIL[a.detail]) for d in results]}, 0


HELP = """Handy Index（コマンドライン）
  HandyIndex.exe --search 語 [オプション]    検索して、結果を JSON で出す（画面は出さない）
  HandyIndex.exe --list-colls                登録フォルダーの一覧を、JSON で出す
オプション
  --coll 名前        登録フォルダーの名前（1 つだけのときは、省略できる）
  --limit N          最大の件数（既定 50）      --offset N   読み飛ばす件数
  --detail 0|300|800|1500|none   points（語のある文）の長さ（既定 300、0 は出さない）
  --kind 種類        メール・PDF など（繰り返せる）  --from / --to 2026-01-01   期間
  --sender 語        メールの差出人    --order relevance|newest|oldest
  --regex  --case    正規表現で探す / 大文字小文字を区別    --attach both|main|attach
  --no-fold          引用の重複を、まとめない      --thread   件名・名前で、やり取り・系列をまとめる
  --strict-names     まとめるとき、記号の違いを区別する
  --unsearchable     文字が取れていない書類だけ
  --out ファイル     JSON を、ファイルに書く（なければ、標準出力）
終了コード: 0 正常 / 1 登録・索引がない / 2 指定の誤り
"""


def _stdout():
    """画面なし（--windowed）の exe では、標準出力が無い。親のコンソールに繋ぐ（コマンドプロンプトから実行したとき）。"""
    if sys.stdout is not None:
        return sys.stdout
    try:
        import ctypes
        if ctypes.windll.kernel32.AttachConsole(-1):
            sys.stdout = open("CONOUT$", "w", encoding="utf-8")
            return sys.stdout
    except Exception:
        pass
    return None


def main(argv, idx_factory):
    try:
        a = parser().parse_args(argv[1:])
    except SystemExit:
        a = None
    out = _stdout()
    if a is None or a.help or (a.search is None and not a.list_colls):
        if out:
            out.write(HELP)
            out.flush()
        return 0 if (a is not None and a.help) else 2
    data, code = run(idx_factory(), a)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text + "\n")
    elif out:
        out.write(text + "\n")
        out.flush()
    return code
