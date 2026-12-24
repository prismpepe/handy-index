"""検索の入力を、FTS5 の式にする。

書き方: 空白区切りの語は AND / `OR` / `-語`（除外）/ `"語句"`（フレーズ）。
日本語は 1 文字から（「第25期」のように、数字で区切られた 1 文字もそのまま探せる）。
"""
import re

import hs_text

_PART = re.compile(r'(-?)"([^"]*)"|(\S+)')


class QueryError(ValueError):
    pass


def _phrase(raw):
    """語・語句 1 つを、FTS5 のフレーズ（"語 語"）にする。語が無ければ None。"""
    toks = hs_text.tokens(raw, tail=True)             # 索引と同じ分け方（途中の日本語の並びは、そこで終わる）
    if not toks:
        return None
    if len(toks) > 1 and len(toks[-2]) == 2 and hs_text._is_cjk(toks[-1]) and toks[-2][1] == toks[-1]:
        toks.pop()                                    # 語の終わりは、文書のほうが続いていてもよい
    star = "*" if len(toks[-1]) == 1 and hs_text._is_cjk(toks[-1]) else ""       # 1 文字で終わるときは、その字で始まる 2 文字にも当てる
    return '"%s"%s' % (" ".join(toks).replace('"', '""'), star)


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
