"""差し替えの見つけ方。管理ファイルは使わない（Markdown の表と、ファイルの更新日時だけで決める）。

取り出したファイル（…_attachments / …_files）を、操作者が、OCR 済み・パスワード解除済みのものに差し替えたら、ここで見つけて、
Handy Convert を呼び出して、Markdown 化と親の Markdown（メールの添付の表・zip の目次）の書き換えをさせ、そのあと索引を作り直す。
見つけるだけなので、ファイルは書き換えない。フォルダーを移しても、表のリンクと更新日時は変わらないので、そのまま働く。

見つける規則（推測しない）:
- 表の行が指すファイルの更新日時が、その行の Markdown（無ければ、表のある Markdown）より新しい（2 秒より後）→ 同じ名前で差し替え。
  （Convert は、原本を先に書き、Markdown を後に書く。差し替えると、ファイルのほうが新しくなる。反映すると、Markdown が新しくなる。）
- 表にあるのに無くなったもの 1 つと、表に無い新しいもの 1 つ（同じフォルダー）→ その 2 つを、差し替えとみなす。
  複数あるときは、同じフォルダーで、拡張子を除いた名前が同じものだけ対応づける。決まらないものは、何もせず「決められないもの」として返す。
"""
import os
import posixpath
import re

_LINK = re.compile(r"\]\((<[^>]*>|[^)]*)\)")        # 表示名に [ ] が入っていても読めるよう、「](」から読む
_MAIL_HEAD = "| 添付ファイル |"
_ZIP_HEAD = "| 場所 | 種類 | 変換結果 | 状態 |"
SLACK = 2.0                                  # 秒。書き出しの前後の差（原本のあとに Markdown を書く）を、差し替えと見間違えない


def _target(cell):
    m = _LINK.search(cell)
    if not m:
        return None
    t = m.group(1)
    t = t[1:-1] if t.startswith("<") else t
    return t.replace("%3F", "?").replace("%23", "#").replace("%25", "%")


def _cells(line):
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


def rows_of(text):
    """表の行（添付・zip の中身）を、[{"file": 相対パス, "md": 相対パス|None, "derived": bool}] で返す。"""
    rows, mode = [], None
    for line in text.split("\n"):
        if line.startswith("|"):
            if line.startswith(_MAIL_HEAD):
                mode = "mail"; continue
            if line.startswith(_ZIP_HEAD):
                mode = "zip"; continue
            if mode is None or set(line.replace("|", "").strip()) <= set("- :"):
                continue
            c = _cells(line)
            if mode == "mail" and c:
                f = _target(c[0])
                md = _target(c[2]) if len(c) >= 4 and c[2].startswith("[") else None
                if f:
                    rows.append({"file": f, "md": md, "derived": False})
            elif mode == "zip" and len(c) >= 4:
                t = _target(c[2])
                if t and c[2].startswith("原本:"):
                    rows.append({"file": t, "md": None, "derived": False})
                elif t and t.lower().endswith(".md"):
                    rows.append({"file": t[:-3], "md": t, "derived": True})        # 原本を置かない設定のとき、変換結果の名前から求める
        else:
            mode = None
    return rows


def _tracked(rel):
    parts = rel.split("/")
    return not rel.lower().endswith(".md") and not any(p.endswith("_images") for p in parts[:-1])


def analyze(index_md, text=None):
    """1 つの Markdown（メール・zip の目次）の差し替えを調べる。{index_md, pairs, undecided}（相対パスは、index_md のあるフォルダーから）。"""
    if text is None:
        with open(index_md, encoding="utf-8") as f:
            text = f.read()
    rows = rows_of(text)
    base = os.path.dirname(os.path.abspath(index_md))
    pairs, missing = [], []
    idx_m = os.path.getmtime(index_md)
    known = {r["file"] for r in rows}
    dirs = {posixpath.dirname(r["file"]) for r in rows}
    for r in rows:
        f = os.path.join(base, *r["file"].split("/"))
        if os.path.isfile(f):
            ref = idx_m
            if r["md"]:
                mp = os.path.join(base, *r["md"].split("/"))
                if os.path.isfile(mp):
                    ref = os.path.getmtime(mp)
            if os.path.getmtime(f) > ref + SLACK:
                pairs.append((r["file"], r["file"]))
        elif not r["derived"]:
            missing.append(r["file"])
    new = []
    for d in sorted(dirs):
        dd = os.path.join(base, *d.split("/")) if d else base
        try:
            names = os.listdir(dd)
        except OSError:
            continue
        for n in names:
            rel = posixpath.join(d, n) if d else n
            if os.path.isfile(os.path.join(dd, n)) and _tracked(rel) and rel not in known:
                new.append(rel)
    undecided = []
    if len(missing) == 1 and len(new) == 1:
        pairs.append((missing[0], new[0]))
    else:
        by_stem = {}
        for n in new:
            by_stem.setdefault((posixpath.dirname(n), posixpath.splitext(posixpath.basename(n))[0].lower()), []).append(n)
        for m in missing:
            cand = by_stem.get((posixpath.dirname(m), posixpath.splitext(posixpath.basename(m))[0].lower()), [])
            if len(cand) == 1:
                pairs.append((m, cand[0])); new.remove(cand[0])
            else:
                undecided.append("「%s」が無くなっています（どれに差し替えたのか、決められません）" % posixpath.basename(m))
        undecided += ["「%s」は、どの添付の差し替えか、決められません" % posixpath.basename(n) for n in new]
    return {"index_md": index_md, "pairs": pairs, "undecided": undecided}


def find_changes(roots):
    """対象のフォルダーの下を調べ、差し替えのあった Markdown の一覧 [{index_md, pairs, undecided}] を返す。"""
    out = []
    for root in roots:
        for dp, dn, fn in os.walk(root):
            for f in fn:
                if not f.lower().endswith(".md"):
                    continue
                p = os.path.join(dp, f)
                try:
                    with open(p, "rb") as fh:
                        head = fh.read(65536)
                    if _MAIL_HEAD.encode("utf-8") not in head and _ZIP_HEAD.encode("utf-8") not in head:
                        continue
                    a = analyze(p)
                except OSError:
                    continue
                if a["pairs"] or a["undecided"]:
                    out.append(a)
    return out
