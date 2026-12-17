"""検索の入力を、FTS5 の式にする。

書き方: 空白区切りの語は AND / `OR` / `-語`（除外）/ `"語句"`（フレーズ）。
日本語は 2 文字以上（1 文字の語は、案内を出して、受け付けない）。英数字は 1 文字から。
"""
import re

import hs_text

_PART = re.compile(r'(-?)"([^"]*)"|(\S+)')


class QueryError(ValueError):
    pass


def _phrase(raw):
    """語・語句 1 つを、FTS5 のフレーズ（"語 語"）にする。語が無ければ None。1 文字の日本語は、QueryError。"""
    toks = hs_text.tokens(raw)
    if not toks:
        return None
    for t in toks:
        if len(t) == 1 and hs_text._is_cjk(t):
            raise QueryError("日本語の語は、2 文字以上で入力してください（「%s」）。" % raw)
    return '"%s"' % " ".join(toks).replace('"', '""')


def parse(q):
    """(FTS5 の式, 表示用の語の一覧) を返す。空なら ("", [])。"""
    groups, cur, neg, shown = [], [], [], []
    for m in _PART.finditer(q or ""):
        if m.group(3) is not None:
            word = m.group(3)
            if word == "OR":
                if cur:
                    groups.append(cur)
                cur = []
                continue
            negative = word.startswith("-") and len(word) > 1
            raw = word[1:] if negative else word
        else:
            negative, raw = m.group(1) == "-", m.group(2)
        p = _phrase(raw)
        if p is None:
            continue
        if negative:
            neg.append(p)
        else:
            cur.append(p)
            shown.append(raw)
    if cur:
        groups.append(cur)
    if not groups:
        if neg:
            raise QueryError("除外する語だけでは検索できません。探す語を、あわせて入力してください。")
        return "", []
    pos = " OR ".join("(" + " AND ".join(g) + ")" for g in groups)
    expr = "(%s)" % pos
    if neg:
        expr += " NOT (%s)" % " OR ".join(neg)
    return expr, shown
