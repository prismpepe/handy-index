"""検索のための、文字の正規化と分かち書き（2 文字ずつの重なり = bigram）。

- NFKC（全角半角・互換文字を統一）と、大文字小文字の統一。
- 英数字（日本語以外の文字）の並びは、1 語。
- ひらがな・カタカナ・漢字の並びは、2 文字ずつの重なりに分ける（修繕積立金 → 修繕 繕積 積立 立金）。1 文字だけの並びは、そのまま。
- それ以外（記号・空白・句読点）は、区切り。
- 索引には、日本語の並びの最後の 1 文字も入れる。1 文字の語は、前方一致で引ける（第25期 の「第」「期」も当たる）。
FTS5 の unicode61 に、空白で区切って渡す。検索の語も、同じ分け方をして、フレーズとして引く。
"""
import re
import unicodedata

# ひらがな・カタカナ（長音 ー を含む）・漢字（拡張 A・互換）・々
_CJK = re.compile(r"[ぁ-ゖゝ-ゟァ-ヺー-ヿㇰ-ㇿ㐀-䶿一-鿿豈-﫿々〻]")


def normalize(text):
    return unicodedata.normalize("NFKC", text or "").lower()


def loose(text):
    """まとめるための鍵: 全角半角・大小に加えて、記号（かっこ・スラッシュ・下線・ダッシュなど）と空白の違いも無視する。文字と数字だけを残す。"""
    return "".join(c for c in normalize(text) if unicodedata.category(c)[0] not in "PSZC")


def _is_cjk(ch):
    return bool(_CJK.match(ch))


def tokens(text, normalized=False, tail=False):
    """正規化して、語（英数字の並び・日本語の 2 文字）の一覧にする。tail: 日本語の並びの最後の 1 文字も足す（1 文字でも引けるように）。"""
    s = text if normalized else normalize(text)
    out = []
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if _is_cjk(ch):
            j = i
            while j < n and _is_cjk(s[j]):
                j += 1
            run = s[i:j]
            if len(run) == 1:
                out.append(run)
            else:
                out.extend(run[k:k + 2] for k in range(len(run) - 1))
                if tail:
                    out.append(run[-1])
            i = j
        elif ch.isalnum():
            j = i
            while j < n and s[j].isalnum() and not _is_cjk(s[j]):
                j += 1
            out.append(s[i:j])
            i = j
        else:
            i += 1
    return out


def index_text(text):
    """索引に入れる文字列（語を空白で区切ったもの）。"""
    return " ".join(tokens(text, tail=True))


_LINK = re.compile(r"!?\[((?:[^\[\]\n]|\[[^\[\]\n]*\])*)\]\((?:<[^>\n]*>|(?:[^()\n]|\([^()\n]*\))*)\)")


def drop_link_targets(text):
    """Markdown のリンクを、見える文字だけにする（リンク先の URL・パスは、検索にも抜き書きにも出さない）。"""
    return _LINK.sub(r"\1", text or "")

