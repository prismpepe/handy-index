"""Markdown 1 つを読んで、索引に入れる情報にする（Handy Convert の出力の形を読む）。

- HTML のコメントは、本文として読まない。ただし、先頭の「出典」と、「変換の注意」は、別に読み取る。
- 見出しごとの区画（セクション）に分ける。長い区画は、段落の切れ目で分ける。区画ごとに、始まりの行（1 始まり）を持つ。
- メールの先頭（差出人・宛先・日時・添付の表）、zip の目次、種類を読み取る。
"""
import os
import re

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_ORIGIN_HEAD = "Handy Convert 出典"
_NOTE_HEAD = "変換の注意"
_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_MAIL_LINE = re.compile(r"^- \*\*(差出人|宛先|Cc|Bcc|日時)\*\*:\s*(.*)$")
_ATT_COUNT = re.compile(r"^- \*\*添付ファイル（(\d+) 件）\*\*:")
_LINK = re.compile(r"\[([^\]]*)\]\((<[^>]*>|[^)]*)\)")        # <…> の中に ) があっても読める（名前に「(1)」が入るとき）
_EXT_KIND = {"pdf": "PDF", "docx": "Word", "doc": "Word", "xlsx": "Excel", "xls": "Excel", "pptx": "PowerPoint", "ppt": "PowerPoint",
             "html": "HTML", "htm": "HTML", "txt": "テキスト", "csv": "表", "zip": "zip"}
CHUNK = 2500                      # 区画の目安の大きさ（文字）。超えたら、段落の切れ目で分ける
# 注意のうち、「検索できない（文字が取れていない）」ことを表すもの
_UNSEARCHABLE = ("文字のないページ", "文字が無く", "OCR が必要", "文字の層がありません", "画像だけ")


def parse_origin(text):
    """先頭の出典コメントを、辞書で返す（無ければ空）。"""
    head = text.lstrip("﻿")
    if not head.startswith("<!-- " + _ORIGIN_HEAD):
        return {}
    out = {}
    for line in head.split("-->", 1)[0].split("\n")[1:]:
        k, sep, v = line.partition(": ")
        if sep:
            out[k.strip()] = v.strip().replace("&#45;", "-")
    return out


def parse_notes(text):
    """変換の注意（コメントの中の箇条書き）の一覧。"""
    notes = []
    for m in _COMMENT.finditer(text):
        body = m.group(0)[4:-3].strip("\n")
        if body.lstrip().startswith(_NOTE_HEAD):
            notes += [l[2:].strip() for l in body.split("\n")[1:] if l.startswith("- ")]
    return notes


_ORIG_LINK = re.compile(r"^原本: \[.*\]\(<.*>\)\s*$")


def strip_comments(text):
    """HTML のコメントと、Handy Convert が足した「原本: [名前](<file:///…>)」の行（パスの中の語で、全文書が当たらないように）を、
    同じ行数の空行に置き換える（行番号を変えないため）。"""
    text = _COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    return "\n".join("" if _ORIG_LINK.match(l) else l for l in text.split("\n"))


def parse_mail(lines):
    """メールの先頭（見出しの下の差出人…・添付の表）を読む。メールでなければ None。"""
    info, atts, count = {}, [], None
    in_table = False
    for l in lines[:80]:
        m = _MAIL_LINE.match(l)
        if m:
            info[m.group(1)] = m.group(2).strip()
            continue
        m = _ATT_COUNT.match(l)
        if m:
            count = int(m.group(1))
            continue
        if l.startswith("|"):
            cells = [c.strip() for c in l.strip().strip("|").split("|")]
            if cells and cells[0] in ("添付ファイル",):
                in_table = True
                continue
            if in_table and not set(l.replace("|", "").strip()) <= set("- :"):
                links = _LINK.findall(l)
                if links:
                    atts.append({"name": links[0][0], "orig": links[0][1], "md": links[1][1] if len(links) > 1 else ""})
        elif in_table and l.strip() == "---":
            break
    if "差出人" not in info and count is None:
        return None
    return {"from": info.get("差出人", ""), "to": info.get("宛先", ""), "cc": info.get("Cc", ""), "date": info.get("日時", ""),
            "attach_count": count or len(atts), "attachments": atts}


def detect_kind(text, origin, mail, path):
    if origin.get("type"):
        return origin["type"]
    if mail is not None:
        return "メール"
    m = re.search(r"\.([a-z0-9]+)\.md$", os.path.basename(path).lower())          # 出典のない古い変換: 名前の規則（X.pdf.md）から
    if m and m.group(1) in _EXT_KIND:
        return _EXT_KIND[m.group(1)]
    if "## 内容" in text and "| 場所 | 種類 | 変換結果 | 状態 |" in text:
        return "zip"
    return "Markdown"


def sections(text):
    """[(見出し, 始まりの行（1 始まり）, 本文)] 。コメントは除いたうえで読む。"""
    lines = strip_comments(text).split("\n")
    secs, cur_h, cur_line, buf = [], "", 1, []
    fenced = False

    def flush():
        body = "\n".join(buf).strip("\n")
        if body.strip() or cur_h:
            secs.append((cur_h, cur_line, body))

    for i, l in enumerate(lines, 1):
        if _FENCE.match(l):
            fenced = not fenced
        m = None if fenced else _HEADING.match(l)
        if m:
            flush()
            cur_h, cur_line, buf = m.group(2), i, [l]
        else:
            buf.append(l)
    flush()
    # 長い区画は、空行（段落）の切れ目で分ける
    out = []
    for h, ln, body in secs:
        if len(body) <= CHUNK:
            out.append((h, ln, body))
            continue
        cur, cur_ln, off = [], ln, 0
        for k, bl in enumerate(body.split("\n")):
            cur.append(bl)
            if bl.strip() == "" and sum(len(x) + 1 for x in cur) >= CHUNK:
                out.append((h, cur_ln, "\n".join(cur).strip("\n")))
                cur, cur_ln = [], ln + k + 1
        if "".join(cur).strip():
            out.append((h, cur_ln, "\n".join(cur).strip("\n")))
    return out


def read(path, text):
    """索引に入れる情報を、辞書で返す。"""
    origin = parse_origin(text)
    notes = parse_notes(text)
    body_lines = strip_comments(text).split("\n")
    title = next((m.group(2) for m in (_HEADING.match(l) for l in body_lines) if m and True), "") or os.path.splitext(os.path.basename(path))[0]
    title = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", title).split())          # 制御文字（pptx の縦タブなど）を空白にする
    mail = parse_mail(body_lines)
    kind = detect_kind(text, origin, mail, path)
    unsearchable = any(any(k in n for k in _UNSEARCHABLE) for n in notes)
    return {"title": title, "origin": origin, "notes": notes, "mail": mail, "kind": kind, "unsearchable": unsearchable,
            "sections": sections(text)}
