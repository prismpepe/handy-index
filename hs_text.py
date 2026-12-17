"""検索のための、文字の正規化と分かち書き（2 文字ずつの重なり = bigram）。

- NFKC（全角半角・互換文字を統一）と、大文字小文字の統一。
- 英数字（日本語以外の文字）の並びは、1 語。
- ひらがな・カタカナ・漢字の並びは、2 文字ずつの重なりに分ける（修繕積立金 → 修繕 繕積 積立 立金）。1 文字だけの並びは、そのまま。
- それ以外（記号・空白・句読点）は、区切り。
FTS5 の unicode61 に、空白で区切って渡す。検索の語も、同じ分け方をして、フレーズとして引く。
"""
import re
import unicodedata

# ひらがな・カタカナ（長音 ー を含む）・漢字（拡張 A・互換）・々
_CJK = re.compile(r"[ぁ-ゖゝ-ゟァ-ヺー-ヿㇰ-ㇿ㐀-䶿一-鿿豈-﫿々〻]")


_GAP = re.compile(r"(?<=[%s])[ \t\u3000\r\n]+(?=[%s])" % (_CJK.pattern[1:-1], _CJK.pattern[1:-1]))


def normalize(text):
    return unicodedata.normalize("NFKC", text or "").lower()


def join_gaps(s):
    """日本語の文字と文字のあいだの空白・改行を取る（PDF の折り返しや、見出しの空白で、語が割れるため。
    「くらしスクエア ダウンローダー」を「スクエアダウンローダ」で探せるようにする）。"""
    return _GAP.sub("", s)


def _is_cjk(ch):
    return bool(_CJK.match(ch))


def tokens(text, normalized=False):
    """正規化して、語（英数字の並び・日本語の 2 文字）の一覧にする。"""
    s = join_gaps(text if normalized else normalize(text))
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
    return " ".join(tokens(text))


def loose_re(word):
    """語を、日本語の文字のあいだの空白・折り返しを許して探す正規表現にする（正規化したあとの文字列に当てる）。"""
    out = []
    for i, ch in enumerate(word):
        if i and _is_cjk(ch) and _is_cjk(word[i - 1]):
            out.append(r"[ \t\u3000\r\n]*")
        out.append(re.escape(ch))
    return re.compile("".join(out))
