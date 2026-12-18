"""「まとめ」: 用途（検索の対象）› カテゴリー（任意）› テーマ › 切り取った場所。書き出し（AI 用・原稿用）と、個人情報の伏せ字。

- 切り取りは、文書の場所（相対パス・行・見出し）への参照で持つ。本文は写さない（書き出すときに、索引から読む）。
  索引を作り直しても残る（文書の表とは別の表）。同じ場所を、複数のテーマに入れてよい。
- 書き出しは、読むだけ。文書は、書き換えない。
"""
import json
import re
import time

import hs_text

_SCHEMA = """
CREATE TABLE IF NOT EXISTS themes (id INTEGER PRIMARY KEY, coll TEXT NOT NULL, category TEXT NOT NULL DEFAULT '', name TEXT NOT NULL,
  created TEXT, UNIQUE (coll, category, name));
CREATE TABLE IF NOT EXISTS clips (id INTEGER PRIMARY KEY, theme_id INTEGER NOT NULL, rel TEXT NOT NULL, heading TEXT, line INTEGER,
  note TEXT, added TEXT, UNIQUE (theme_id, rel, line));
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


class Themes:
    def __init__(self, idx):
        self.idx = idx
        self.db = idx.db
        self.db.executescript(_SCHEMA)

    # ---- テーマ・切り取り ----
    def themes(self, coll):
        """用途の、全テーマと切り取り。[{id, category, name, clips: [{id, rel, heading, line, title, date, kind, snippet, missing}]}]"""
        out = []
        for t in self.db.execute("SELECT * FROM themes WHERE coll=? ORDER BY category, name", (coll,)).fetchall():
            clips = []
            for c in self.db.execute("SELECT * FROM clips WHERE theme_id=? ORDER BY id", (t["id"],)).fetchall():
                d = self._doc(coll, c["rel"])
                sec = self._section(d["id"], c["line"]) if d else None
                clips.append({"id": c["id"], "rel": c["rel"], "heading": c["heading"] or "", "line": c["line"], "note": c["note"] or "",
                              "title": d["title"] if d else c["rel"], "date": (d["date"] if d else "") or "", "kind": d["kind"] if d else "",
                              "snippet": " ".join((sec["text"] if sec else "").split())[:80], "missing": d is None, "doc_id": d["id"] if d else 0})
            out.append({"id": t["id"], "category": t["category"], "name": t["name"], "clips": clips})
        return out

    def add_clip(self, coll, theme, category, rel, line, heading="", note=""):
        """テーマ（無ければ作る）に、場所を足す。同じ場所が、もうあれば、足さない。(テーマの id, 足したか) を返す。"""
        theme, category = (theme or "").strip(), (category or "").strip()
        if not theme:
            raise ValueError("テーマの名前を入れてください。")
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO themes (coll, category, name, created) VALUES (?,?,?,?)", (coll, category, theme, now))
            tid = self.db.execute("SELECT id FROM themes WHERE coll=? AND category=? AND name=?", (coll, category, theme)).fetchone()[0]
            cur = self.db.execute("INSERT OR IGNORE INTO clips (theme_id, rel, heading, line, note, added) VALUES (?,?,?,?,?,?)",
                                  (tid, rel, heading, int(line or 1), note, now))
        return tid, cur.rowcount > 0

    def add_clips(self, coll, theme, category, rows):
        """まとめて足す。rows: [(rel, line, heading)]。(足した数, もう入っていた数) を返す。"""
        added = dup = 0
        for rel, line, heading in rows:
            _, ok = self.add_clip(coll, theme, category, rel, line, heading)
            added += ok
            dup += not ok
        return added, dup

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

    # ---- 用途ごとの設定（伏せ字の初期値・登録した語） ----
    def get_mask(self, coll):
        r = self.db.execute("SELECT v FROM meta WHERE k=?", ("mask:" + coll,)).fetchone()
        d = json.loads(r[0]) if r else {}
        return {"on": bool(d.get("on", False)), "words": d.get("words", [])}

    def set_mask(self, coll, on, words):
        words = [[str(a).strip(), str(b).strip() or "［伏せ字］"] for a, b in words if str(a).strip()]
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", ("mask:" + coll, json.dumps({"on": bool(on), "words": words}, ensure_ascii=False)))

    # ---- 書き出し ----
    def export(self, coll, scope, fmt="ai", size="16000", mask=None, clip="800", split=True):
        """scope: {"theme": id} | {"category": 名前} | {"coll": True}。fmt: "ai"（小さい LLM に渡す、短い形）か "draft"（原稿用）。
        size: "4000" … "64000" "none"（AI 用の、1 つにまとめる文字数の上限）。clip: AI 用の、1 か所あたりの本文の長さ（"300" "800" "1500" "none"）。
        split: 上限に入りきらないとき、捨てずに、パートに分ける（False なら、入らない分は入れない）。mask: {"on": bool, "words": [[語, 代わり]…]}（None なら、用途の設定）。
        {"text"（先頭のパート）, "parts": [文…], "report": {...}, "omitted": 入らなかった数, "count": 入れた数} を返す。"""
        mask = mask if mask is not None else self.get_mask(coll)
        masker = _Masker(mask.get("on"), mask.get("words") or [])
        themes = self._scoped(coll, scope)
        cap = SIZES.get(str(size), 16000) if fmt == "ai" else None
        limit = CLIP_CHARS.get(str(clip), 800) if fmt == "ai" else None
        seen = set()                               # 書き出した行（引用の重複を、1 回だけにする）
        head = self._head(coll, scope, themes, fmt)
        entries = []                               # (テーマの見出し, 1 か所の文)。あとで、上限ごとに、パートに詰める
        for t in themes:
            clips = [self._clip_data(coll, c) for c in self.db.execute("SELECT * FROM clips WHERE theme_id=?", (t["id"],)).fetchall()]
            clips.sort(key=lambda c: (c["date"] or "9999", c["rel"], c["line"]))          # 古い順（元のメールが先 → 引用が省ける）
            th = self._theme_head(t, fmt)
            if not clips:
                entries.append((th, ""))
            for n, c in enumerate(clips, 1):
                body = self._cut(self._body(c, seen, fmt), limit)
                entries.append((th, masker.apply(self._format(c, body, fmt, n, masker), True)))
        parts, cur, cur_th, used, count, omitted = [], [], None, len(head), 0, 0
        for th, text in entries:
            add = (th if th != cur_th else "") + text
            if cap is not None and cur and used + len(add) > cap:
                if not split:
                    omitted += 1
                    continue
                parts.append(cur); cur, cur_th, used = [], None, len(head)
                add = th + text
            if cap is not None and not cur and len(head) + len(add) > cap:          # 1 か所だけで、上限を超えるときは、切り詰める
                add = add[:max(200, cap - len(head) - 40)] + "\n…（長いので、ここまで）\n"
            cur.append(add); cur_th = th; used += len(add); count += bool(text)
        if cur or not parts:
            parts.append(cur)
        n = len(parts)
        texts = []
        for i, blocks in enumerate(parts, 1):
            tx = head + ("（パート %d / %d）\n\n" % (i, n) if n > 1 else "") + "".join(blocks)
            if omitted and i == n:
                tx += "\n（ほか %d 件は、文字数の上限のため、入っていません）\n" % omitted
            texts.append(tx)
        text = texts[0]
        report = masker.report()
        return {"text": text, "parts": texts, "count": count, "omitted": omitted, "report": report,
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

    def _head(self, coll, scope, themes, fmt):
        if fmt == "ai":
            return "# 資料（用途: %s）\n出典つきの抜き書きです。\n\n" % coll
        return ""

    def _theme_head(self, t, fmt):
        cat = (t["category"] + " › ") if t["category"] else ""
        return ("## %s%s\n\n" % (cat, t["name"])) if fmt == "ai" else ("## %s%s\n\n" % (cat, t["name"]))

    def _doc(self, coll, rel):
        return self.db.execute("SELECT * FROM docs WHERE coll=? AND rel=?", (coll, rel)).fetchone()

    def _section(self, doc_id, line):
        r = self.db.execute("SELECT * FROM sec WHERE doc_id=? AND line=? ORDER BY ord LIMIT 1", (doc_id, line)).fetchone()
        return r or self.db.execute("SELECT * FROM sec WHERE doc_id=? AND line<=? ORDER BY line DESC LIMIT 1", (doc_id, line)).fetchone()

    def _clip_data(self, coll, c):
        d = self._doc(coll, c["rel"])
        sec = self._section(d["id"], c["line"]) if d else None
        return {"rel": c["rel"], "line": c["line"], "heading": c["heading"] or "", "note": c["note"] or "", "missing": d is None,
                "title": d["title"] if d else c["rel"], "date": (d["date"] if d else "") or "", "from": (d["mail_from"] if d else "") or "",
                "kind": d["kind"] if d else "", "path": d["path"] if d else "", "text": sec["text"] if sec else ""}

    @staticmethod
    def _cut(body, limit):
        """1 か所の本文を、limit 文字までにする（行の切れ目で）。"""
        if limit is None or len(body) <= limit:
            return body
        out, n = [], 0
        for l in body.split("\n"):
            if n + len(l) > limit and out:
                break
            out.append(l[:limit]); n += len(l) + 1
        return "\n".join(out).rstrip() + "\n…（以下は、出典の文書で）"

    @staticmethod
    def _key(line):
        k = "".join(hs_text.normalize(line.lstrip("> \t").replace(">", "")).split())
        return k if len(k) >= 12 else ""

    def _body(self, c, seen, fmt):
        """本文。AI 用は、見出しの行と、すでに書き出した引用の行を省く（引用の重複は、1 回だけ）。"""
        if c["missing"]:
            return "（元の文書が、索引に見つかりません）"
        lines, out, skipped = c["text"].split("\n"), [], False
        for i, l in enumerate(lines):
            if i == 0 and l.lstrip().startswith("#"):
                continue
            k = self._key(l)
            if l.lstrip().startswith(">") and k and k in seen:
                skipped = True
                continue
            if k:
                seen.add(k)
            out.append(l)
        body = "\n".join(out).strip("\n")
        body = re.sub(r"\n{3,}", "\n\n", body)
        if skipped:
            body += "\n（引用のうち、すでに書いた文は省きました）"
        return body

    def _format(self, c, body, fmt, n, masker):
        date = (c["date"] or "")[:10]
        if fmt == "ai":
            who = masker.who(c["from"]) if c["from"] else ""
            meta = "｜".join(x for x in (date, who, c["rel"] + ((" › " + c["heading"]) if c["heading"] and c["heading"] != c["title"] else "")) if x)
            return "[%d] %s\n%s\n\n" % (n, c["title"], meta + "\n" + body)
        head = c["title"] + (("　" + date) if date else "")
        quote = "\n".join("> " + l if l.strip() else ">" for l in body.split("\n"))
        src = "出典: %s%s" % (c["rel"], (" › " + c["heading"]) if c["heading"] and c["heading"] != c["title"] else "")
        link = (" ・ <file:///%s>" % c["path"].replace("\\", "/").replace(" ", "%20")) if c["path"] else ""
        note = ("\n\nメモ: " + c["note"]) if c["note"] else ""
        return "### %s\n\n%s\n\n%s%s%s\n\n" % (head, quote, src, link, note)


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
