"""「テーマ」: 対象（検索の対象）› カテゴリー（任意）› テーマ › 切り取った場所。書き出し（AI 用・原稿用）と、個人情報の伏せ字。

- 抜粋は、文書の場所（相対パス・行・見出し）への参照で持つ。本文は写さない（書き出すときに、索引から読む）。
  索引を作り直しても残る（文書の表とは別の表）。同じ場所を、複数のテーマに入れてよい。
- 書き出しは、読むだけ。文書は、書き換えない。
"""
import json
import os
import re
import time
from urllib.parse import quote, unquote
from urllib.request import url2pathname

import hs_text

_SCHEMA = """
CREATE TABLE IF NOT EXISTS themes (id INTEGER PRIMARY KEY, coll TEXT NOT NULL, category TEXT NOT NULL DEFAULT '', name TEXT NOT NULL,
  created TEXT, UNIQUE (coll, category, name));
CREATE TABLE IF NOT EXISTS clips (id INTEGER PRIMARY KEY, theme_id INTEGER NOT NULL, rel TEXT NOT NULL, heading TEXT, line INTEGER,
  note TEXT, added TEXT, words TEXT, UNIQUE (theme_id, rel, line));
CREATE INDEX IF NOT EXISTS clips_theme ON clips (theme_id);
"""

SIZES = {"4000": 4000, "8000": 8000, "16000": 16000, "32000": 32000, "64000": 64000, "none": None}
CLIP_CHARS = {"300": 300, "800": 800, "1500": 1500, "none": None}          # AI 用: 1 か所あたりの、本文の長さの上限

# ---- 個人情報の伏せ字（パターンで見つかるものだけ。名前は、登録した語だけ） ----
_PATTERNS = [
    ("メールアドレス", re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+"), "[メールアドレス]"),
    ("URL", re.compile(r"https?://[^\s)>\]」』]*(?:[A-Za-z0-9_\-]{16,}|\?[^\s)>\]」』]+)[^\s)>\]」』]*"), "[URL]"),
    ("郵便番号", re.compile(r"〒\s?\d{3}-?\d{4}|(?<!\d)\d{3}-\d{4}(?!\d)"), "[郵便番号]"),
    ("電話番号", re.compile(r"(?<![\d-])0\d{1,4}[-‐ー−]\d{1,4}[-‐ー−]\d{3,4}(?![\d-])|(?<![\d-])0[789]0\d{8}(?!\d)"), "[電話番号]"),
]
_HEADER = re.compile(r"^(\s*(?:>\s*)*)- \*\*(差出人|宛先|Cc|Bcc)\*\*:\s*(.*)$")


_RE_PAREN = re.compile(r"[(（][^)）]*[)）]")
_RE_SITE = re.compile(r"\s[-–—|｜]\s[^-–—|｜]*$")


def stem_key(rel):
    """名前が変わった文書を探し直す鍵。ファイル名（拡張子の前）から、かっこの中（更新日など）と、終わりの「 - サイト名」を除き、空白・記号を除いたもの。"""
    import unicodedata
    base = os.path.splitext(os.path.basename(rel.replace("\\", "/")))[0]
    base = re.sub(r"\.(txt|pdf|docx?|xlsx?|pptx?|html?|mhtml?|csv|json|eml|msg)$", "", base, flags=re.I)        # Convert の「名前.pdf.md」の、元の拡張子も除く
    t = unicodedata.normalize("NFKC", base).casefold()
    t = _RE_SITE.sub("", _RE_PAREN.sub("", t).rstrip())
    return re.sub(r"[\s_\-・.,、。:：!！?？'’\"]+", "", t)


def name_key(rel):
    """文書名（ファイル名。拡張子の前）の並べ替えの鍵。全角半角・大小を同じに見て、数字は、数の大きさで比べる（第2回 < 第10回）。"""
    import unicodedata
    base = os.path.splitext(os.path.basename(rel.replace("\\", "/")))[0]
    t = unicodedata.normalize("NFKC", base).casefold()
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", t) if p]


def anchor_of(text):
    """区画の目印（本文の冒頭。空白を除く）。行がずれても、同じ区画を見分けるために覚えておく。"""
    return "".join((text or "").split())[:120]


def locate(clip, sections):
    """テーマの項目が指していた区画を、いまの区画の中から探す。sections: [(見出し, 行, 本文)]。
    見つかれば (行, 目印)。決められなければ None（推測しない）。"""
    heading, anchor, line = clip["heading"] or "", clip["anchor"], clip["line"]
    if not sections:                                             # 本文が空の文書: 文書全体を指す項目は、そのまま
        return None if heading else (line if line > 0 else 1, "")
    at = None
    for s in sections:
        if at is None or (line > 0 and s[1] <= line):
            at = s
    first = sections[0]
    if not heading and 0 < line <= first[1]:                    # 文書全体を指す項目（言葉を入れずに探して入れたもの）は、先頭のまま
        return first[1], anchor_of(first[2])
    if anchor and at[1] == line and anchor_of(at[2]) == anchor:  # 覚えた行の中身が同じなら、そのまま
        return at[1], anchor
    cands = [s for s in sections if (s[0] or "") == heading]
    exact = [s for s in cands if anchor_of(s[2]) == anchor] if anchor else cands
    found = None
    if line > 0 and at in exact:
        found = at
    elif len(exact) == 1:
        found = exact[0]
    elif not exact and len(cands) == 1:          # 見出しは 1 つだけで、本文が直された
        found = cands[0]
    elif not heading and line < 0:                               # 「元の文書なし」になっていた、文書全体を指す項目
        found = first
    return (found[1], anchor_of(found[2])) if found else None


def read_words(path):
    """伏せる語のファイル（.txt / .md）を読む。1 行に「語=代わりの言葉」。# の行は無視し、行頭の - は付いていてもよい。[(語, 代わり)] を返す。"""
    try:
        with open(path, "rb") as f:
            data = f.read(1_000_001)
    except OSError:
        raise ValueError("伏せる語のファイルを読めません: %s" % path)
    if len(data) > 1_000_000:
        raise ValueError("伏せる語のファイルが大きすぎます（1MB まで）: %s" % path)
    for enc in ("utf-8-sig", "cp932"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            pass
    else:
        raise ValueError("伏せる語のファイルの文字コードが読めません（UTF-8 で保存してください）: %s" % path)
    out = []
    for line in text.splitlines():
        line = re.sub(r"^[-*+]\s+", "", line.strip())
        if not line or line.startswith("#"):
            continue
        a, _, b = re.sub("＝", "=", line).partition("=") if "=" in line or "＝" in line else (line, "", "")
        if a.strip():
            out.append((a.strip(), b.strip() or "［伏せ字］"))
    return out


class Themes:
    def __init__(self, idx):
        self.idx = idx
        self.db = idx.db
        self.db.executescript(_SCHEMA)
        have = [r[1] for r in self.db.execute("PRAGMA table_info(clips)")]
        for col, decl in (("words", "TEXT"), ("anchor", "TEXT"), ("lost", "INTEGER NOT NULL DEFAULT 0")):
            if col not in have:
                self.db.execute("ALTER TABLE clips ADD COLUMN %s %s" % (col, decl))

    # ---- テーマ・抜粋 ----
    def themes(self, coll):
        """対象の、全テーマと抜粋。[{id, category, name, clips: [{id, rel, heading, line, title, date, kind, snippet, missing}]}]"""
        out = []
        for t in self.db.execute("SELECT * FROM themes WHERE coll=? ORDER BY category, name", (coll,)).fetchall():
            clips = []
            for c in self.db.execute("SELECT * FROM clips WHERE theme_id=? ORDER BY id", (t["id"],)).fetchall():
                d = None if dict(c).get("lost") else self._doc(coll, c["rel"])
                sec = self._section(d["id"], c["line"]) if d else None
                clips.append({"id": c["id"], "rel": c["rel"], "heading": c["heading"] or "", "line": c["line"], "note": c["note"] or "",
                              "title": d["title"] if d else c["rel"], "date": self._when(coll, d)[0], "kind": d["kind"] if d else "",
                              "snippet": " ".join((sec["text"] if sec else "").split())[:80], "missing": d is None, "doc_id": d["id"] if d else 0})
            out.append({"id": t["id"], "category": t["category"], "name": t["name"], "clips": clips})
        return out

    def add_clip(self, coll, theme, category, rel, line, heading="", note="", words=None):
        """テーマ（無ければ作る）に、場所を足す。同じ場所が、もうあれば、足さない。(テーマの id, 足したか) を返す。"""
        theme, category = (theme or "").strip(), (category or "").strip()
        if not theme:
            raise ValueError("テーマの名前を入れてください。")
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO themes (coll, category, name, created) VALUES (?,?,?,?)", (coll, category, theme, now))
            tid = self.db.execute("SELECT id FROM themes WHERE coll=? AND category=? AND name=?", (coll, category, theme)).fetchone()[0]
            d = self._doc(coll, rel)
            sec = self._section(d["id"], int(line or 1)) if d else None
            cur = self.db.execute("INSERT OR IGNORE INTO clips (theme_id, rel, heading, line, note, added, words, anchor) VALUES (?,?,?,?,?,?,?,?)",
                                  (tid, rel, heading, int(line or 1), note, now, json.dumps(list(words or []), ensure_ascii=False), anchor_of(sec["text"]) if sec else None))
        return tid, cur.rowcount > 0

    def add_clips(self, coll, theme, category, rows, words=None):
        """まとめて足す。rows: [(rel, line, heading)]。words: 検索した語（書き出しで、要点を選ぶのに使う）。(足した数, もう入っていた数) を返す。"""
        added = dup = 0
        for rel, line, heading in rows:
            _, ok = self.add_clip(coll, theme, category, rel, line, heading, words=words)
            added += ok
            dup += not ok
        return added, dup

    # ---- フォルダーの変化と、テーマの項目 ----
    def _db_sections(self, coll, rel):
        d = self._doc(coll, rel)
        if d is None:
            return None
        return [(r["heading"], r["line"], r["text"]) for r in self.db.execute("SELECT heading, line, text FROM sec WHERE doc_id=? ORDER BY ord", (d["id"],))]

    def _clips(self, coll):
        return self.db.execute("SELECT c.*, t.category AS category, t.name AS theme FROM clips c JOIN themes t ON t.id = c.theme_id WHERE t.coll=? ORDER BY c.id", (coll,)).fetchall()

    def remember(self, coll):
        """目印をまだ持たない項目（以前の版で足したもの）に、いまの索引の目印を付ける。見出しが違う所には付けない。更新の前に呼ぶ。"""
        with self.db:
            for c in self._clips(coll):
                if c["anchor"] or c["lost"]:
                    continue
                d = self._doc(coll, c["rel"])
                sec = self._section(d["id"], c["line"]) if d else None
                if not sec:
                    continue
                heading = c["heading"] or ""
                # 見出しが違っても、その見出しがどこにも無ければ、いま画面に出している中身を正とする
                if (sec["heading"] or "") == heading or not self.db.execute("SELECT 1 FROM sec WHERE doc_id=? AND IFNULL(heading,'')=?", (d["id"], heading)).fetchone():
                    self.db.execute("UPDATE clips SET anchor=? WHERE id=?", (anchor_of(sec["text"]), c["id"]))

    def _place_of(self, c, lookup, added):
        """項目の、変化の後の場所 (rel, 行, 目印)。決められなければ None。lookup(rel) は区画の一覧（文書が無ければ None）。
        名前が変わった文書は、新しく現れた文書の中に、名前が同じ（更新日・サイト名を除く）ものが 1 つだけあれば、そちら。"""
        rel = c["rel"]
        secs = lookup(rel)
        renamed = secs is None
        if renamed:
            cand = [r for r in added if stem_key(r) == stem_key(rel)]
            if len(cand) != 1:
                return None
            rel, secs = cand[0], lookup(cand[0])
        got = locate(c, secs)
        if got is None and renamed and secs and 0 < c["line"] <= secs[0][1]:        # 先頭を指していた項目: 題の見出しは、名前と一緒に変わる
            got = (secs[0][1], anchor_of(secs[0][2]))
        return (rel,) + got if got else None

    def impact(self, coll, lookup, added):
        """索引を書き換える前に、影響を調べる。いま見えている項目のうち、{"moved": 場所が自動で直るもの, "lost": 元の場所がなくなるもの}。"""
        out = {"moved": [], "lost": []}
        for c in self._clips(coll):
            if c["lost"] or self._doc(coll, c["rel"]) is None:
                continue                                    # すでに「元の文書なし」のものは、重ねて知らせない
            got = self._place_of(c, lookup, added)
            whole = not c["heading"] and got is not None and got[0] == c["rel"] and c["line"] <= got[1]          # 文書全体を指す項目の行合わせは、知らせない
            key = "lost" if got is None else "moved" if not whole and (got[0], got[1]) != (c["rel"], c["line"]) else ""
            if key:
                out[key].append({"id": c["id"], "theme": ((c["category"] + " › ") if c["category"] else "") + c["theme"], "rel": c["rel"], "heading": c["heading"] or "（先頭）"})
        return out

    def reconcile(self, coll, added, remove=()):
        """索引を更新した後に、項目の場所を合わせる。remove（項目の id）は、元の場所がなくなっていれば、取り除く。
        場所が決められない項目は、消さずに「元の文書なし」にする（行は負の番号にして、同じ行に足せるようにする）。"""
        remove = {int(x) for x in remove}
        cache = {}

        def lookup(rel):
            if rel not in cache:
                cache[rel] = self._db_sections(coll, rel)
            return cache[rel]

        with self.db:
            plan = [(c, self._place_of(c, lookup, added)) for c in self._clips(coll)]
            for c, got in plan:                              # 行の入れ替わりがぶつからないように、動くものは、いったん全部どける
                if got is None or c["lost"] or (got[0], got[1]) != (c["rel"], c["line"]):
                    self.db.execute("UPDATE clips SET line=? WHERE id=?", (-c["id"], c["id"]))
            for c, got in plan:
                if got is None:
                    if c["id"] in remove:
                        self.db.execute("DELETE FROM clips WHERE id=?", (c["id"],))
                    else:
                        self.db.execute("UPDATE clips SET lost=1 WHERE id=?", (c["id"],))
                    continue
                rel, line, anchor = got
                if self.db.execute("SELECT 1 FROM clips WHERE theme_id=? AND rel=? AND line=? AND id<>?", (c["theme_id"], rel, line, c["id"])).fetchone():
                    self.db.execute("DELETE FROM clips WHERE id=?", (c["id"],))        # 同じ場所が 2 つになった: 1 つにする
                else:
                    self.db.execute("UPDATE clips SET rel=?, line=?, anchor=?, lost=0 WHERE id=?", (rel, line, anchor, c["id"]))

    def summary(self, coll):
        """この対象の、テーマの規模（テーマの数・テーマに入っている文書の数。clips は、同じ文書の複数の箇所を 1 件と数える）。"""
        t = self.db.execute("SELECT COUNT(*) FROM themes WHERE coll=?", (coll,)).fetchone()[0]
        c = self.db.execute("SELECT COUNT(*) FROM (SELECT DISTINCT c.theme_id, c.rel FROM clips c JOIN themes t ON t.id = c.theme_id WHERE t.coll=?)", (coll,)).fetchone()[0]
        return {"themes": t, "clips": c}

    def drop_themes(self, coll):
        """この対象の、テーマと抜粋をすべて消す（伏せ字の設定は、残す）。"""
        with self.db:
            self.db.execute("DELETE FROM clips WHERE theme_id IN (SELECT id FROM themes WHERE coll=?)", (coll,))
            self.db.execute("DELETE FROM themes WHERE coll=?", (coll,))

    def drop_coll(self, coll):
        """この対象を外すときなど: テーマと抜粋に加えて、伏せ字の設定も消す。"""
        self.drop_themes(coll)
        with self.db:
            self.db.execute("DELETE FROM meta WHERE k=?", ("mask:" + coll,))

    def delete_category(self, coll, category):
        """このカテゴリーのテーマ（と抜粋）を、すべて消す。消したテーマの数を返す。"""
        ids = [r[0] for r in self.db.execute("SELECT id FROM themes WHERE coll=? AND category=?", (coll, category or ""))]
        for i in ids:
            self.delete_theme(i)
        return len(ids)

    def rename_category(self, coll, old, new):
        new = (new or "").strip()
        if new == old:
            return
        dup = self.db.execute("SELECT a.name FROM themes a JOIN themes b ON a.coll=b.coll AND a.name=b.name WHERE a.coll=? AND a.category=? AND b.category=?", (coll, old, new)).fetchone()
        if dup:
            raise ValueError("変更先のカテゴリーに、同じ名前のテーマ「%s」があります。" % dup[0])
        with self.db:
            self.db.execute("UPDATE themes SET category=? WHERE coll=? AND category=?", (new, coll, old))

    def create_theme(self, coll, theme, category=""):
        """空のテーマを作る（あれば、その id）。"""
        theme, category = (theme or "").strip(), (category or "").strip()
        if not theme:
            raise ValueError("テーマの名前を入れてください。")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO themes (coll, category, name, created) VALUES (?,?,?,?)", (coll, category, theme, time.strftime("%Y-%m-%dT%H:%M:%S")))
        return self.db.execute("SELECT id FROM themes WHERE coll=? AND category=? AND name=?", (coll, category, theme)).fetchone()[0]

    def move_clips(self, clip_ids, to_theme_id, copy=False):
        """抜粋を、別のテーマへ移す（copy なら、コピー）。行き先に、同じ場所が、もうあれば、重ねない。(移した・コピーした数) を返す。"""
        n = 0
        with self.db:
            for cid in clip_ids:
                c = self.db.execute("SELECT * FROM clips WHERE id=?", (cid,)).fetchone()
                if not c or c["theme_id"] == to_theme_id:
                    continue
                line = c["line"]
                if c["lost"]:                          # 「元の文書なし」の行は、項目ごとの負の番号（コピーは、別の番号にする）
                    line = min(self.db.execute("SELECT MIN(line) FROM clips").fetchone()[0], 0) - 1
                cur = self.db.execute("INSERT OR IGNORE INTO clips (theme_id, rel, heading, line, note, added, words, anchor, lost) VALUES (?,?,?,?,?,?,?,?,?)",
                                      (to_theme_id, c["rel"], c["heading"], line, c["note"], c["added"], c["words"], c["anchor"], c["lost"]))
                n += cur.rowcount
                if not copy:
                    self.db.execute("DELETE FROM clips WHERE id=?", (cid,))
        return n

    def remove_clip(self, clip_id):
        with self.db:
            self.db.execute("DELETE FROM clips WHERE id=?", (clip_id,))

    def rename_theme(self, theme_id, name, category=None):
        name = (name or "").strip()
        if not name:
            raise ValueError("テーマの名前を入れてください。")
        t = self.db.execute("SELECT * FROM themes WHERE id=?", (theme_id,)).fetchone()
        cat = t["category"] if category is None else category.strip()
        dup = self.db.execute("SELECT id FROM themes WHERE coll=? AND category=? AND name=? AND id<>?", (t["coll"], cat, name, theme_id)).fetchone()
        if dup:
            raise ValueError("同じカテゴリーに、同じ名前のテーマがあります。")
        with self.db:
            self.db.execute("UPDATE themes SET name=?, category=? WHERE id=?", (name, cat, theme_id))

    def delete_theme(self, theme_id):
        with self.db:
            self.db.execute("DELETE FROM clips WHERE theme_id=?", (theme_id,))
            self.db.execute("DELETE FROM themes WHERE id=?", (theme_id,))

    # ---- 対象ごとの設定（伏せ字の初期値・登録した語） ----
    def get_mask(self, coll):
        r = self.db.execute("SELECT v FROM meta WHERE k=?", ("mask:" + coll,)).fetchone()
        d = json.loads(r[0]) if r else {}
        out = {"on": bool(d.get("on", False)), "words": d.get("words", [])}          # words は、以前の版で画面に入力した語（ファイルに移すまで残る）
        if d.get("file"):
            out["file"] = d["file"]
        return out

    def set_mask(self, coll, on, words=None, file=None):
        """words・file は、None なら今のまま（file は "" で外す）。"""
        cur = self.get_mask(coll)
        words = cur["words"] if words is None else [[str(a).strip(), str(b).strip() or "［伏せ字］"] for a, b in words if str(a).strip()]
        d = {"on": bool(on), "words": words, "file": cur.get("file", "") if file is None else str(file)}
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", ("mask:" + coll, json.dumps(d, ensure_ascii=False)))

    # ---- 書き出し ----
    def export(self, coll, scope, fmt="ai", size="16000", mask=None, clip="800", split=True, order="date"):
        """scope: {"theme": id} | {"category": 名前} | {"coll": True}。fmt: "ai"（小さい LLM に渡す、短い形）か "draft"（原稿用）。
        size: "4000" … "64000" "none"（AI 用の、1 つにまとめる文字数の上限）。
        clip: AI 用の、1 か所あたりの詳しさ。"list"（1 行ずつの一覧）"300"（要点）"800"（ふつう）"1500"（長め）"none"（全文）。
        本文は、先頭を切るのではなく、検索した語のある文を抜き出す（語が無いときは、先頭から）。語は ** で強調する。出典は、番号つきで、リンクを付ける。
        order: 1 つのテーマの中の並び。"date"（日付順。既定）"name"（文書名＝ファイル名の順。数字は、数の大きさで比べる）"added"（追加した順）。
        split: 上限に入りきらないとき、捨てずに、パートに分ける（False なら、入らない分は入れない）。mask: {"on": bool, "words": [[語, 代わり]…]}（None なら、対象の設定）。
        {"text"（先頭のパート）, "parts": [文…], "report": {...}, "omitted": 入らなかった数, "count": 入れた数} を返す。"""
        mask = mask if mask is not None else self.get_mask(coll)
        words = mask.get("words") or []
        if mask.get("on") and mask.get("file"):
            words = read_words(mask["file"]) + [tuple(w) for w in words]          # 読めないときは ValueError（伏せないまま書き出さない）。以前に入力した語も、消すまでは使う
        masker = _Masker(mask.get("on"), words)
        themes = self._scoped(coll, scope)
        cap = SIZES.get(str(size), 16000) if fmt == "ai" else None
        mode = str(clip) if fmt == "ai" else "draft"
        limit = CLIP_CHARS.get(mode, 800) if mode not in ("list", "draft") else None
        seen = set()                               # 書き出した行（引用の重複を、1 回だけにする）
        head = self._head(coll, fmt, mode)
        entries, n, gone, lost = [], 0, 0, 0       # (テーマの見出し, 1 か所の文, 目次の 1 行, 続きの見出し, 文書の番号)。あとで、上限ごとに、パートに詰める
        for t in themes:
            clips = [self._clip_data(coll, c) for c in self.db.execute("SELECT * FROM clips WHERE theme_id=?", (t["id"],)).fetchall()]
            if order == "name":
                clips.sort(key=lambda c: (name_key(c["rel"]), c["line"]))               # 文書名（ファイル名）の順。ファイルの日付が、発行の順とは限らないとき
            elif order != "added":
                clips.sort(key=lambda c: (c["date"] or "9999", c["rel"], c["line"]))          # 古い順（元のメールが先 → 引用が省ける）
            docs = {}                                  # 文書 1 件にまとめる（並びは、その文書の最初の箇所の位置）
            for c in clips:
                docs.setdefault(c["rel"], []).append(c)
            groups = []
            for places in docs.values():
                here = sorted((c for c in places if not c["missing"]), key=lambda c: c["line"])        # 元の場所が無い箇所は入れず、件数を書く
                if here:
                    groups.append(here)
                    lost += len(places) - len(here)
                else:
                    gone += 1
            th = self._theme_head(t, fmt, len(groups))
            if not groups:
                entries.append((th, "", "", "", 0))
            for places in groups:
                n += 1
                first = places[0]
                title = self._plain(first["title"])
                toc = "" if (fmt != "ai" or mode == "list") else "%d. [%s%s](#clip-%d)\n" % (n, title, ("（" + (first["date"] or "")[:10] + "）") if first["date"] else "", n)
                for k, text in enumerate(self._format(places, n, fmt, mode, limit, seen, masker)):
                    entries.append((th, masker.apply(text, True), masker.apply(toc, False) if toc and not k else "",
                                    masker.apply("### [%d] %s（続き）\n\n" % (n, title), True) if k and fmt == "ai" else "", n))
        parts, cur, cur_th, used, count, omitted = [], [], None, len(head), 0, 0
        done = set()
        for th, text, toc, cont, num in entries:
            add = (th if th != cur_th else "") + text
            if cap is not None and cur and used + len(add) + len(toc) > cap:
                if not split:
                    omitted += 1
                    continue
                parts.append(cur); cur, cur_th, used = [], None, len(head)
                text = cont + text                                                  # 文書の途中でパートが変わるときは、見出しを付け直す
                add = th + text
            if cap is not None and not cur and len(head) + len(add) > cap:          # 1 か所だけで、上限を超えるときは、切り詰める
                add = add[:max(200, cap - len(head) - 40)] + "\n\n…（長いので、ここまで）\n\n"
            cur.append((add, toc)); cur_th = th; used += len(add) + len(toc)
            if text and num not in done:
                done.add(num); count += 1
        if cur or not parts:
            parts.append(cur)
        k = len(parts)
        texts = []
        for i, blocks in enumerate(parts, 1):
            tocs = "".join(t for _, t in blocks)
            body = "".join(b for b, _ in blocks)
            tx = head + ("（パート %d / %d）\n\n" % (i, k) if k > 1 else "") + (("## 目次\n\n" + tocs + "\n") if tocs else "") + body
            if omitted and i == k:
                tx += "\n（ほか %d 件は、文字数の上限のため、入っていません）\n" % omitted
            if gone and i == k:
                tx += "\n（ほか %d 件は、元の文書がないため、入っていません）\n" % gone
            if lost and i == k:
                tx += "\n（%d か所は、元の場所がないため、入っていません）\n" % lost
            texts.append(tx)
        report = masker.report()
        return {"text": texts[0], "parts": texts, "count": count, "omitted": omitted, "gone": gone, "lost": lost, "report": report,
                "warning": ("名前など、パターンで見つけられないものは、伏せていません。登録した語だけを、置き換えています。" if mask.get("on") else "")}

    # ---- 内部 ----
    def _scoped(self, coll, scope):
        if scope.get("theme"):
            rows = self.db.execute("SELECT * FROM themes WHERE id=? AND coll=?", (scope["theme"], coll)).fetchall()
        elif "category" in scope:
            rows = self.db.execute("SELECT * FROM themes WHERE coll=? AND category=? ORDER BY name", (coll, scope["category"] or "")).fetchall()
        else:
            rows = self.db.execute("SELECT * FROM themes WHERE coll=? ORDER BY category, name", (coll,)).fetchall()
        return rows

    @staticmethod
    def _head(coll, fmt, mode):
        if fmt != "ai":
            return ""
        how = "1 件ずつの一覧" if mode == "list" else "検索した語のある文を抜き出した要点（語は **強調**）"
        guide = "番号つきの 1 行が 1 件です。" if mode == "list" else "「### [番号]」の見出しが、1 件の始まりです（目次の項目から、そこへ飛べます）。"
        return "# 文書目録（%s）\n\n%sです。%s「出典」のリンクから、元の文書を開けます。全文は、その文書で読めます。\n\n" % (coll, how, guide)

    @staticmethod
    def _theme_head(t, fmt, n=0):
        cat = (t["category"] + " › ") if t["category"] else ""
        return "## %s%s（%d 件）\n\n" % (cat, t["name"], n) if fmt == "ai" else "## %s%s\n\n" % (cat, t["name"])

    def _doc(self, coll, rel):
        return self.db.execute("SELECT * FROM docs WHERE coll=? AND rel=?", (coll, rel)).fetchone()

    def _when(self, coll, d):
        """(日付, 差出人)。メールの添付・zip の中の文書は、変換した日ではなく、親（メール・zip の目次）の日付と差出人。"""
        if d is None:
            return "", ""
        rel = d["rel"].replace("\\", "/")
        if '"via": "フォルダー"' in (d["origin"] or ""):
            return d["date"] or "", ""                                    # フォルダーの中の文書は、それ自身の日付（目次の日付ではない）
        for mark in ("_attachments/", "_files/"):
            i = rel.find(mark)
            if i >= 0:
                par = self._doc(coll, rel[:i] + ".md")
                if par is not None:
                    return par["date"] or d["date"] or "", par["mail_from"] or d["mail_from"] or ""
        return d["date"] or "", d["mail_from"] or ""

    def _section(self, doc_id, line):
        r = self.db.execute("SELECT * FROM sec WHERE doc_id=? AND line=? ORDER BY ord LIMIT 1", (doc_id, line)).fetchone()
        return r or self.db.execute("SELECT * FROM sec WHERE doc_id=? AND line<=? ORDER BY line DESC LIMIT 1", (doc_id, line)).fetchone()

    def _clip_data(self, coll, c):
        d = None if dict(c).get("lost") else self._doc(coll, c["rel"])
        sec = self._section(d["id"], c["line"]) if d else None
        try:
            words = json.loads(c["words"] or "[]")
        except (ValueError, KeyError, IndexError):
            words = []
        return {"rel": c["rel"], "line": c["line"], "heading": c["heading"] or "", "note": c["note"] or "", "missing": d is None, "words": words,
                "title": d["title"] if d else c["rel"], "date": self._when(coll, d)[0], "from": self._when(coll, d)[1],
                "kind": d["kind"] if d else "", "path": d["path"] if d else "", "text": sec["text"] if sec else "", "place": self._place(d)}

    @staticmethod
    def _place(d):
        """フォルダーの変換で作った文書の、元の場所（フォルダーの階層）。それ以外は空。"""
        try:
            o = json.loads(d["origin"] or "{}") if d else {}
        except ValueError:
            return ""
        return o.get("container", "") if o.get("via") == "フォルダー" else ""

    @staticmethod
    def _key(line):
        k = "".join(hs_text.normalize(line.lstrip("> \t").replace(">", "")).split())
        return k if len(k) >= 12 else ""

    def _lines(self, c, seen):
        """本文の行（見出し・メールの先頭・署名より後・すでに書いた引用を除く）。"""
        out = []
        for i, l in enumerate(c["text"].split("\n")):
            t = l.strip()
            if (i == 0 and t.startswith("#")) or t.startswith("- **") or not t or _TABLE.match(t):
                continue
            if _SIGN.match(t) and not t.startswith(">") and out:
                break                                                     # 署名より後は、読まない
            k = self._key(l)
            if t.startswith(">") and k and k in seen:
                continue
            if k:
                seen.add(k)
            out.append(t.lstrip("> ").strip() if t.startswith(">") else t)
        return out

    def _relink(self, text, base):
        """抜き書きの中の、相対パスのリンク・画像（元の文書の場所が基準）を、目録のどこからでも開けるリンクに書き換える。
        Web とメールのリンクは、そのまま。行き先のファイルが無いものと、base が無いとき（個人情報を伏せる）は、文字だけにする。"""
        def sub(m):
            label, target = m.group(1), m.group(2).strip("<>")
            if re.match(r"(?:https?|mailto):", target, re.I):
                return m.group(0)
            if base and not target.startswith("#"):
                if target.lower().startswith("file:"):
                    path = url2pathname(unquote(target[5:]))
                else:
                    path = os.path.join(base, unquote(target.split("#")[0]))
                if os.path.isfile(path):
                    return "[%s](<%s>)" % (label, self._url(os.path.normpath(path)))
            return label
        return _MDLINK.sub(sub, text)

    @staticmethod
    def _visible(text):
        """画面で見える長さを量るための、リンク先を除いた文字列。"""
        return _MDLINK.sub(lambda m: m.group(1), text)

    @staticmethod
    def _emph(text, words):
        parts = _URLPART.split(text)          # 奇数番目は、リンク先・URL（強調を入れると、壊れる）
        for w in sorted({w for w in words if len(w) >= 2}, key=len, reverse=True):
            if "**" not in w:
                parts[::2] = [re.sub("(%s)" % re.escape(w), r"**\1**", p, flags=re.I) for p in parts[::2]]
        return "".join(p if i % 2 else p.replace("****", "") for i, p in enumerate(parts))

    def _excerpt(self, c, seen, limit):
        """要点。語（検索した語）のある文を、前から順に抜き出す。語が無いとき・見つからないときは、先頭から。limit 文字まで。"""
        lines = [self._relink(l, c.get("base")) for l in self._lines(c, seen)]
        units = [u for l in lines for u in _UNIT.findall(l) if u.strip()]
        ws = [hs_text.normalize(w) for w in c["words"] if w]
        hits = [u for u in units if ws and any(w in hs_text.normalize(u) for w in ws)] if ws else []
        if ws and not hits:                                              # 語が、本文でなく、メールの先頭・添付の表にだけあるとき: その行を出す
            for l in c["text"].split("\n"):
                t = self._relink(l.strip(), c.get("base"))
                if (t.startswith("- **") or _TABLE.match(t)) and any(w in hs_text.normalize(t) for w in ws) and not set(t) <= set("|-: "):
                    hits.append(re.sub(r"\s*\|\s*", "｜", t.strip("|").strip()) if t.startswith("|") else t.replace("**", ""))
        chosen = hits or units
        out, n = [], 0
        for u in chosen:
            u = u.strip()
            size = len(self._visible(u))
            if size > 160:                                                # 長い文は、語のまわりだけ（途中で切れるので、リンクは文字にする）
                u = self._visible(u)
                k = min([x for x in (hs_text.normalize(u).find(w) for w in ws) if x >= 0] or [0])
                u = ("…" if k > 60 else "") + u[max(0, k - 60):k + 100] + "…"
                size = len(u)
            if out and limit is not None and n + size > limit:
                break
            out.append(u); n += size
        more = len(chosen) > len(out)
        return [self._emph(u, c["words"]) for u in out], more

    @staticmethod
    def _plain(t):
        """見出し・リンクの名前に使う文字列（Markdown の記号を、そのまま効かせない）。"""
        return re.sub(r"\s+", " ", re.sub(r"([\[\]*_`])", r"\\\1", t or "")).strip()

    @staticmethod
    def _url(path):
        p = path.replace("\\", "/")
        for a, b in (("%", "%25"), ("#", "%23"), ("?", "%3F"), ("<", "%3C"), (">", "%3E")):
            p = p.replace(a, b)
        # 空白（全角も）は符号にする。抜き書きを整えるときに、連続する空白がまとめられて、行き先が変わるのを防ぐ
        p = re.sub(r"\s", lambda m: quote(m.group(0)), p)
        return "file:///" + p

    def _src(self, c, masker):
        """出典（Markdown のリンク）。個人情報を伏せるときは、利用者名の入るパスを出さず、文書名だけ。"""
        label = self._plain(c["rel"] + ((" › " + c["heading"]) if c["heading"] and c["heading"] != c["title"] else ""))
        if masker.on or not c["path"]:
            return label
        return "[%s](<%s>)" % (label, self._url(c["path"]))

    @staticmethod
    def _clean(u):
        """抜粋の 1 文から、元の Markdown の行頭の記号（- ・ 1. > #）を取って、1 つの項目にする。"""
        u = re.sub(r"^\s*(?:(?:[-*+](?=\s)|[・●○■□▪▫◆◇▶▷]|\d+[.)．）](?=\s)|#{1,6}(?=\s)|>)+\s*)+", "", u.strip())
        return re.sub(r"\s+", " ", u).strip()

    def _format(self, places, n, fmt, mode, limit, seen, masker):
        """文書 1 件分（places: 同じ文書の箇所）を、文のかたまりの並びで返す。2 つ目からは、パートを分けられる。"""
        first = places[0]
        date = (first["date"] or "")[:10]
        many = len(places) > 1
        src = self._src(dict(first, heading="") if many else first, masker)
        places = [dict(c, base="" if masker.on or not c["path"] else os.path.dirname(c["path"])) for c in places]
        title = self._plain(first["title"])
        label = lambda c: self._plain(c["heading"] or "（先頭）")
        if fmt == "draft":
            out = []
            for k, c in enumerate(places):
                body = "\n".join(self._lines_draft(c, seen))
                quote = "\n".join("> " + l if l.strip() else ">" for l in body.split("\n"))
                text = "### %s\n\n" % (title + (("　" + date) if date else "")) if not k else ""
                text += quote + "\n\n"
                if k == len(places) - 1:
                    notes = "".join("\n\nメモ: " + p["note"] for p in places if p["note"])
                    text += "出典: %s%s\n\n" % (src, notes)
                out.append(text)
            return out
        who = masker.who(first["from"]) if first["from"] else ""
        meta = " ／ ".join(x for x in (("日付: " + date) if date else "", ("差出人: " + who) if who else "", "種類: " + first["kind"] if first["kind"] else "", ("場所: " + masker.apply(self._plain(first["place"]))) if first.get("place") else "") if x)
        if mode == "list":
            ex, more = self._excerpt(first, seen, 70)
            head = self._clean(ex[0]) if ex else ""
            return ["%d. **%s**　%s　%s%s　出典: %s\n" % (n, title, date, ("（" + who + "）") if who else "", (" — " + head) if head else "", src)]
        out = []
        for k, c in enumerate(places):
            ex, more = self._excerpt(c, seen, limit if limit is not None else 10 ** 6)
            items = [u for u in (self._clean(u) for u in ex) if u]
            body = "\n".join("- " + u for u in items) if items else "- （本文なし）"
            tail = "\n- …（ほかの内容は、出典で）" if more else ""
            text = '### <a id="clip-%d"></a>[%d] %s\n\n%s\n\n**出典**: %s\n\n' % (n, n, title, meta, src) if not k else ""
            out.append(text + "**要点**%s\n\n%s%s\n\n" % ("（%s）" % label(c) if many else "", body, tail))
        return out

    def _lines_draft(self, c, seen):
        """原稿用: 本文を、そのまま（見出しの行だけ除く）。"""
        out = []
        for i, l in enumerate(c["text"].split("\n")):
            if i == 0 and l.lstrip().startswith("#"):
                continue
            out.append(self._relink(l, c.get("base")))
        return [re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip("\n")]


_SIGN = re.compile(r"^(?:--\s?|[―ー─━＝=＿_*＊]{5,}|Sent from my .*|-----Original Message-----)$")          # 署名の始まり（「---」は、メールの先頭と本文の仕切りなので、違う）
_TABLE = re.compile(r"^\|.*\|$")
# [文字](リンク先) と ![代替](画像)。文字は [] の入れ子を 1 段、リンク先は <…> か、() の入れ子を 1 段まで
_MDLINK = re.compile(r"!?\[((?:[^\[\]]|\[[^\[\]]*\])*)\]\((<[^>]*>|(?:[^()\s]|\([^()\s]*\))+)(?:\s+\"[^\"]*\")?\)")
_URLPART = re.compile(r"(\]\(<[^>]*>\)|\]\([^)\s]*\)|<?https?://[^\s>)]+>?)")
# 1 文（。！？で切る。リンク先や URL の中の ? ! では切らない）
_UNIT = re.compile(r"(?:\]\(<[^>]*>\)|\]\([^)\s]*\)|https?://[^\s>)]+|[^。！？!?])+[。！？!?]?")


class _Masker:
    """伏せ字。on でなければ、何もしない。数えて、報告に出す。"""

    def __init__(self, on, words):
        self.on = bool(on)
        self.words = sorted([(a, b) for a, b in words if a], key=lambda x: -len(x[0]))
        self.counts = {}
        self.people = {}

    def _n(self, name, k=1):
        self.counts[name] = self.counts.get(name, 0) + k

    def who(self, sender):
        """差出人の表示。伏せ字のときは「差出人 A」。"""
        if not self.on:
            return sender
        key = re.sub(r"\s*[(<（].*$", "", sender).strip() or sender
        if key not in self.people:
            self._n("差出人の名前")
            n = len(_PATTERNS[0][1].findall(sender))
            if n:
                self._n("メールアドレス", n)
            self.people[key] = "差出人 " + _letter(len(self.people))
        return self.people[key]

    def apply(self, text, headers=False):
        if not self.on:
            return text
        out = []
        for line in text.split("\n"):
            m = _HEADER.match(line)
            if m:                                                              # メールの先頭: 差出人は「差出人 A」、宛先・Cc は略す
                self._n("メールの先頭の名前・宛先")
                n = len(_PATTERNS[0][1].findall(m.group(3)))
                if n:
                    self._n("メールアドレス", n)
                out.append("%s- **%s**: %s" % (m.group(1), m.group(2), self.who(m.group(3)) if m.group(2) == "差出人" else "（略）"))
                continue
            out.append(line)
        text = "\n".join(out)
        for name, rx, sub in _PATTERNS:
            text, n = rx.subn(sub, text)
            if n:
                self._n(name, n)
        for a, b in self.words:
            n = text.count(a)
            if n:
                text = text.replace(a, b)
                self._n("登録した語", n)
        return text

    def report(self):
        return dict(self.counts)


def _letter(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s
