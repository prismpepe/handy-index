"""差し替えの見つけ方（Handy Convert の refresh.py と同じ規則。管理ファイル .handy-convert.json を読む）。

取り出したフォルダー（…_attachments / …_files）の中のファイルを、操作者が差し替えたら、ここで見つけて、
Handy Convert を呼び出して、Markdown 化と親の Markdown の書き換えをさせ、そのあと索引を作り直す。
見つけるだけなので、ファイルは書き換えない。
"""
import hashlib
import json
import os
import posixpath

MANIFEST = ".handy-convert.json"


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _tracked(rel):
    parts = rel.split("/")
    return not rel.lower().endswith(".md") and not any(p.endswith("_images") for p in parts[:-1]) and parts[-1] != MANIFEST


def _load(folder):
    try:
        with open(os.path.join(folder, MANIFEST), encoding="utf-8") as f:
            m = json.load(f)
        return m if isinstance(m, dict) and isinstance(m.get("files"), dict) else None
    except (OSError, ValueError):
        return None


def detect(folder):
    man = _load(folder)
    if man is None:
        return {"pairs": [], "undecided": []}
    cur = {}
    for dp, dn, fn in os.walk(folder):
        for f in fn:
            rel = os.path.relpath(os.path.join(dp, f), folder).replace("\\", "/")
            if _tracked(rel):
                cur[rel] = os.path.join(dp, f)
    pairs = []
    for rel, info in man["files"].items():
        p = cur.get(rel)
        if p is None:
            continue
        st = os.stat(p)
        if (st.st_size != info.get("size") or st.st_mtime_ns != info.get("mtime_ns")) and _sha(p) != info.get("sha256"):
            pairs.append((rel, rel))
    missing = sorted(r for r in man["files"] if r not in cur)
    new = sorted(r for r in cur if r not in man["files"])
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
                undecided.append("「%s」が無くなっています（どれに差し替えたのか、決められません）" % m)
        undecided += ["「%s」は、どの添付の差し替えか、決められません" % n for n in new]
    return {"pairs": pairs, "undecided": undecided}


def find_changes(roots):
    """対象のフォルダーの下を調べ、差し替えのあったフォルダーの一覧 [{folder, parent, pairs, undecided}] を返す。"""
    out = []
    for root in roots:
        for dp, dn, fn in os.walk(root):
            if MANIFEST in fn:
                d = detect(dp)
                if d["pairs"] or d["undecided"]:
                    man = _load(dp) or {}
                    out.append({"folder": dp, "parent": man.get("parent", ""), "pairs": d["pairs"], "undecided": d["undecided"]})
    return out
