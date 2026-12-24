"""索引（SQLite + FTS5）の作成・更新・検索。

- 本文は、見出しごとの区画（sec）に分けて、分かち書きした文字列を FTS5（fts。rowid = sec.id）に入れる。
- 更新は、更新日時とサイズが同じものは読み直さない。消えたものは外す。索引に入れなかったものは、理由つきで skipped に残す。
- 検索のたびに、関連の強い順（BM25。見出しを重く）か、日付順で、文書ごとにまとめて返す。
"""
import json
import os
import re
import sqlite3
import time

import hs_doc
import hs_query
import hs_text

MAX_FILE = 5 * 1024 * 1024          # 1 ファイルの上限（超えたら、索引に入れない）
SCHEMA_VERSION = 6          # 索引の作り方を変えたら上げる（起動時に、文書の索引だけを作り直しの対象にする。対象のフォルダーの設定は残す）

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS colls (name TEXT PRIMARY KEY, roots TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS docs (
  id INTEGER PRIMARY KEY, coll TEXT NOT NULL, path TEXT NOT NULL, rel TEXT NOT NULL, mtime REAL, size INTEGER,
  kind TEXT, title TEXT, date TEXT, mail_from TEXT, mail_to TEXT, has_attach INTEGER DEFAULT 0, unsearchable INTEGER DEFAULT 0,
  origin TEXT, notes TEXT, attachments TEXT, UNIQUE (coll, path));
CREATE INDEX IF NOT EXISTS docs_coll ON docs (coll);
CREATE TABLE IF NOT EXISTS sec (id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL, ord INTEGER, heading TEXT, line INTEGER, text TEXT);
CREATE INDEX IF NOT EXISTS sec_doc ON sec (doc_id);
CREATE TABLE IF NOT EXISTS skipped (coll TEXT, path TEXT, reason TEXT, PRIMARY KEY (coll, path));
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(heading, body, folder, tokenize='unicode61 remove_diacritics 0');
"""


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts))


def _mail_date(s):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})", s or "")
    return "%s-%s-%sT%s:%s:%s" % m.groups() if m else None


def _read_text(path):
    with open(path, "rb") as f:
        data = f.read()
    for enc in ("utf-8-sig", "cp932"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace")


class Index:
    def __init__(self, db_path):
        self.path = db_path
        if db_path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self.last_total = 0
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        if db_path != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(_SCHEMA)
        row = self.db.execute("SELECT v FROM meta WHERE k='ver'").fetchone()
        if row is None or row[0] != str(SCHEMA_VERSION):
            with self.db:
                self.db.executescript("DROP TABLE fts; DELETE FROM sec; DELETE FROM docs; DELETE FROM skipped;")         # fts は、列が変わることがあるので、作り直す
                self.db.executescript(_SCHEMA)
                self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('ver', ?)", (str(SCHEMA_VERSION),))

    def close(self):
        self.db.close()

    # ---- コレクション ----
    def set_collection(self, name, roots):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO colls (name, roots) VALUES (?, ?)", (name, json.dumps(list(roots), ensure_ascii=False)))

    def collections(self):
        return {r["name"]: json.loads(r["roots"]) for r in self.db.execute("SELECT name, roots FROM colls ORDER BY name")}

    def delete_collection(self, name):
        with self.db:
            ids = [r[0] for r in self.db.execute("SELECT id FROM docs WHERE coll=?", (name,))]
            for i in ids:
                self._drop_doc(i)
            self.db.execute("DELETE FROM skipped WHERE coll=?", (name,))
            self.db.execute("DELETE FROM colls WHERE name=?", (name,))
            self.db.execute("DELETE FROM meta WHERE k=?", ("built:" + name,))                # 「索引を作り終えた」印も、消す（足し直したら、最初から）

    # ---- フォルダーの状態 ----
    def missing_roots(self, name):
        """開けないフォルダー（ドライブが繋がっていない・移動・削除）。区別はしない。"""
        out = []
        for r in self.collections().get(name) or []:
            try:
                with os.scandir(r):
                    pass
            except OSError:
                out.append(r)
        return out

    def _scan(self, roots):
        """フォルダーの中の .md。{道の鍵: (道, ルート)} と、索引に入れない重複の鍵。"""
        files = {}
        for r in roots:
            for p in self._walk(r):
                files[os.path.normcase(os.path.abspath(p))] = (os.path.abspath(p), r)
        # 変換前の原本の .md（X.md）は、変換結果（X.md.md）が隣にあるとき、重複なので、索引に入れない
        dup = {k for k in files if os.path.normcase(files[k][0]) + ".md" in files}
        return files, dup

    @staticmethod
    def _rel(path, root):
        return os.path.relpath(path, root).replace("\\", "/")

    def changes(self, name):
        """索引を書き換えずに、フォルダーとの違いを調べる。文書の場所（相対）で比べるので、フォルダーを移しただけなら、変化は無い。
        {"added": [rel], "changed": [rel], "removed": [rel], "paths": {rel: いまの道}}。"""
        files, dup = self._scan(self.collections().get(name) or [])
        have = {r["rel"]: r for r in self.db.execute("SELECT rel, mtime, size FROM docs WHERE coll=?", (name,))}
        out = {"added": [], "changed": [], "removed": [], "paths": {}}
        for key, (path, root) in sorted(files.items()):
            if key in dup:
                continue
            rel = self._rel(path, root)
            try:
                st = os.stat(path)
            except OSError:
                continue
            if st.st_size > MAX_FILE:
                continue
            out["paths"][rel] = path
            old = have.get(rel)
            if old is None:
                out["added"].append(rel)
            elif abs((old["mtime"] or 0) - st.st_mtime) >= 1e-3 or old["size"] != st.st_size:
                out["changed"].append(rel)
        out["removed"] = sorted(set(have) - set(out["paths"]))
        return out

    def parse_sections(self, path):
        """索引に入れるときと同じ読み方で、区画を返す。[(見出し, 行, 本文)]"""
        return hs_doc.read(path, _read_text(path))["sections"]

    # ---- 更新 ----
    def _drop_doc(self, doc_id):
        for (sid,) in self.db.execute("SELECT id FROM sec WHERE doc_id=?", (doc_id,)).fetchall():
            self.db.execute("DELETE FROM fts WHERE rowid=?", (sid,))
        self.db.execute("DELETE FROM sec WHERE doc_id=?", (doc_id,))
        self.db.execute("DELETE FROM docs WHERE id=?", (doc_id,))

    @staticmethod
    def _walk(root):
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if not d.startswith(".")]
            for f in fn:
                if f.lower().endswith(".md"):
                    yield os.path.join(dp, f)

    def update(self, name, progress=None, cancel=None):
        """コレクションの索引を、差分で更新する。戻り値: 件数の辞書。progress(done, total, path)、cancel() が真なら中止。"""
        roots = self.collections().get(name)
        if roots is None:
            raise KeyError(name)
        if self.missing_roots(name):                 # 開けないときは、何も消さない（索引はそのまま）
            return {"added": 0, "updated": 0, "unchanged": 0, "removed": 0, "skipped": 0, "total": 0, "unavailable": True}
        files, dup = self._scan(roots)
        have = {r["path"]: r for r in self.db.execute("SELECT id, path, mtime, size FROM docs WHERE coll=?", (name,))}
        stats = {"added": 0, "updated": 0, "unchanged": 0, "removed": 0, "skipped": 0, "total": len(files) - len(dup)}
        done = 0
        with self.db:
            self.db.execute("DELETE FROM skipped WHERE coll=?", (name,))
            for key, (path, root) in sorted(files.items()):
                if cancel and cancel():
                    stats["cancelled"] = True
                    break
                done += 1
                if progress and (done % 20 == 0 or done == stats["total"]):
                    progress(done, stats["total"], path)
                if key in dup:
                    self._skip(name, path, "変換前の原本（隣に変換結果の .md.md があります）")
                    continue
                try:
                    st = os.stat(path)
                except OSError as e:
                    self._skip(name, path, "読めません（%s）" % e)
                    stats["skipped"] += 1
                    continue
                old = have.pop(path, None)
                if old and abs((old["mtime"] or 0) - st.st_mtime) < 1e-3 and old["size"] == st.st_size:
                    stats["unchanged"] += 1
                    continue
                if st.st_size > MAX_FILE:
                    self._skip(name, path, "大きすぎます（%d MB。上限 %d MB）" % (st.st_size // (1024 * 1024), MAX_FILE // (1024 * 1024)))
                    stats["skipped"] += 1
                    if old:
                        self._drop_doc(old["id"])
                    continue
                try:
                    text = _read_text(path)
                except OSError as e:
                    self._skip(name, path, "読めません（%s）" % e)
                    stats["skipped"] += 1
                    continue
                if old:
                    self._drop_doc(old["id"])
                    stats["updated"] += 1
                else:
                    stats["added"] += 1
                self._add_doc(name, path, root, st, text)
            if not stats.get("cancelled") and self.missing_roots(name):     # 更新の途中でフォルダーが開けなくなった: 消さない
                stats["unavailable"] = True
            elif not stats.get("cancelled"):
                for path, old in have.items():          # 消えたもの
                    self._drop_doc(old["id"])
                    stats["removed"] += 1
        return stats

    def _skip(self, coll, path, reason):
        self.db.execute("INSERT OR REPLACE INTO skipped (coll, path, reason) VALUES (?, ?, ?)", (coll, path, reason))

    def _add_doc(self, coll, path, root, st, text):
        info = hs_doc.read(path, text)
        mail = info["mail"]
        date = (_mail_date(mail["date"]) if mail else None) or _iso(st.st_mtime)
        org = info["origin"] or {}
        in_folder = org.get("via") == "フォルダー"
        if in_folder and not mail and org.get("path"):
            try:
                date = _iso(os.stat(org["path"]).st_mtime)          # フォルダーの変換: 変換した日ではなく、元のファイルの更新日
            except OSError:
                pass
        cur = self.db.execute(
            "INSERT INTO docs (coll, path, rel, mtime, size, kind, title, date, mail_from, mail_to, has_attach, unsearchable, origin, notes, attachments)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (coll, path, os.path.relpath(path, root).replace("\\", "/"), st.st_mtime, st.st_size, info["kind"], info["title"], date,
             mail["from"] if mail else None, ((mail["to"] + " " + mail["cc"]).strip() if mail else None),
             1 if (mail and mail["attach_count"]) else 0, 1 if info["unsearchable"] else 0,
             json.dumps(info["origin"], ensure_ascii=False), json.dumps(info["notes"], ensure_ascii=False),
             json.dumps(mail["attachments"] if mail else [], ensure_ascii=False)))
        doc_id = cur.lastrowid
        for k, (heading, line, body) in enumerate(info["sections"]):
            c = self.db.execute("INSERT INTO sec (doc_id, ord, heading, line, text) VALUES (?,?,?,?,?)", (doc_id, k, heading, line, body))
            # 題とファイル名も、最初の区画の見出しに足して、題・ファイル名で見つかるようにする（Editor / Viewer の一覧の検索と同じ）
            stem = os.path.basename(path)[:-3]
            h = heading if k else " ".join(dict.fromkeys(x for x in (info["title"], heading, stem) if x))      # フォルダーの名前は、別の列（階層で表示のときだけ探す）
            self.db.execute("INSERT INTO fts (rowid, heading, body, folder) VALUES (?,?,?,?)", (c.lastrowid, hs_text.index_text(hs_text.drop_link_targets(h)), hs_text.index_text(hs_text.drop_link_targets(body)),
                                                                                   hs_text.index_text(org.get("container")) if in_folder and not k else ""))

    # ---- 検索 ----
    def skipped(self, coll=None):
        q = "SELECT coll, path, reason FROM skipped" + (" WHERE coll=?" if coll else "") + " ORDER BY path"
        return [dict(r) for r in self.db.execute(q, (coll,) if coll else ())]

    def stats(self, coll=None):
        w, a = (" WHERE coll=?", (coll,)) if coll else ("", ())
        return {"docs": self.db.execute("SELECT COUNT(*) FROM docs" + w, a).fetchone()[0],
                "skipped": self.db.execute("SELECT COUNT(*) FROM skipped" + w, a).fetchone()[0],
                "unsearchable": self.db.execute("SELECT COUNT(*) FROM docs WHERE unsearchable=1" + (" AND coll=?" if coll else ""), a).fetchone()[0],
                "att_no_md": sum(1 for (j,) in self.db.execute("SELECT attachments FROM docs WHERE kind='メール'" + (" AND coll=?" if coll else ""), a) if any(not x.get("md") for x in json.loads(j or "[]")))}

    def search(self, query, coll=None, kinds=None, date_from=None, date_to=None, sender=None, scope=None,
               unsearchable_only=False, folder=None, place=None, order="relevance", limit=100, regex=False, case=False, offset=0, fold=True, thread=False, loose=True, tree=False):
        """文書ごとにまとめた結果の一覧（辞書）。query が空で、unsearchable_only などの絞り込みだけでも使える。
        tree（階層で表示）: フォルダーの名前も探し、フォルダーの文書は、ほかの文書の下にたたまない（どのフォルダーにあるかが分かるように）。"""
        rx = None
        if regex and query.strip():
            try:
                rx = re.compile(query, (0 if case else re.IGNORECASE) | re.MULTILINE)
            except re.error as e:
                raise hs_query.QueryError("正規表現が正しくありません（%s）。" % e)
            expr, shown = "", []
        else:
            expr, shown = hs_query.parse(query)
            if expr and not tree:
                expr = "{heading body} : " + expr
        where, args = [], []
        if coll:
            where.append("d.coll=?"); args.append(coll)
        if kinds:
            where.append("d.kind IN (%s)" % ",".join("?" * len(kinds))); args += list(kinds)
        if not kinds or "フォルダー" not in kinds:
            where.append("d.kind <> 'フォルダー'")                      # 階層ごとの目次は、案内役なので、結果には並べない（種類で「フォルダー」を選べば、出る）
        if date_from:
            where.append("d.date>=?"); args.append(date_from)
        if date_to:
            where.append("d.date<=?"); args.append(date_to + "T23:59:59" if len(date_to) == 10 else date_to)
        if sender:
            where.append("d.mail_from LIKE ?"); args.append("%" + sender + "%")
        if scope in ("main", "attach"):
            # 添付文書 = メールの添付（…_attachments の中）・zip の中（…_files の中）。出典に入れ物がある文書も含める。元文書 = それ以外
            att = "((d.rel LIKE '%\\_attachments/%' ESCAPE '\\' OR d.rel LIKE '%\\_files/%' ESCAPE '\\' OR d.origin LIKE '%\"container\"%') AND d.origin NOT LIKE '%\"via\": \"フォルダー\"%')"      # フォルダーの変換の中身は、添付ではなく、元文書
            where.append(att if scope == "attach" else "NOT " + att)
        elif scope == "none":
            where.append("0")
        if unsearchable_only:
            where.append("d.unsearchable=1")
        if folder:
            where.append("d.rel LIKE ?"); args.append(folder.strip("/").replace("\\", "/") + "/%")
        if place:                                                  # 場所（フォルダー変換の階層。「管理 › 入出金」なら、その下すべて）
            pl = place.strip()
            where.append("(json_extract(d.origin, '$.container') = ? OR json_extract(d.origin, '$.container') LIKE ? ESCAPE '\\')")
            args += [pl, pl.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + " › %"]
        cond = (" AND " + " AND ".join(where)) if where else ""
        results = []
        if rx is not None:
            # 正規表現は、索引では引けないので、絞り込みに合う区画の本文を、そのまま（正規化せずに）読んで当てる
            rows = self.db.execute(
                "SELECT d.id AS doc_id, d.path, d.rel, d.kind, d.title, d.date, d.mail_from, d.has_attach, d.unsearchable, d.origin, d.coll, d.attachments,"
                " s.heading, s.line, s.text, s.ord AS ord, 0 AS score FROM sec s JOIN docs d ON d.id = s.doc_id WHERE 1=1" + cond + " ORDER BY d.id, s.ord", args)
            seen = {}
            for r in rows:
                m = rx.search(r["text"] or "")
                if not m and r["ord"] == 0 and r["doc_id"] not in seen:
                    m = rx.search(os.path.basename(r["path"])) or rx.search(r["title"] or "")      # ファイル名・題でも探す（Editor / Viewer の一覧の検索と同じ）
                    org = json.loads(r["origin"] or "{}") or {}
                    if not m and tree and org.get("via") == "フォルダー":
                        m = rx.search(org.get("container") or "")
                if not m:
                    continue
                if r["doc_id"] in seen:
                    seen[r["doc_id"]]["more"] += 1
                    continue
                seen[r["doc_id"]] = d = self._result(r, [m.group(0)] if m.group(0) else [])
                d["more"] = 0
                results.append(d)
                if len(results) >= 4000:
                    break
        elif expr:
            rows = self.db.execute(
                "SELECT d.id AS doc_id, d.path, d.rel, d.kind, d.title, d.date, d.mail_from, d.has_attach, d.unsearchable, d.origin, d.coll, d.attachments,"
                " s.heading, s.line, s.text, bm25(fts, 6.0, 1.0, 1.0) AS score"
                " FROM fts JOIN sec s ON s.id = fts.rowid JOIN docs d ON d.id = s.doc_id"
                " WHERE fts MATCH ?" + cond + " ORDER BY score LIMIT 4000", [expr] + args).fetchall()
            seen = {}
            for r in rows:
                if r["doc_id"] in seen:
                    seen[r["doc_id"]]["more"] += 1
                    continue
                seen[r["doc_id"]] = d = self._result(r, shown)
                d["more"] = 0
                results.append(d)
        else:
            rows = self.db.execute("SELECT d.id AS doc_id, d.path, d.rel, d.kind, d.title, d.date, d.mail_from, d.has_attach, d.unsearchable, d.origin, d.coll, d.attachments,"
                                   " '' AS heading, 1 AS line, '' AS text, 0 AS score FROM docs d WHERE 1=1" + cond + " LIMIT 20000", args).fetchall()
            results = [dict(self._result(r, []), more=0) for r in rows]
        if not expr and rx is None and order == "relevance":
            order = "newest"                                  # 語が無い（すべて表示）ときは、関連の強さが無いので、新しい順
        if tree:
            for d in results:
                d["placed"] = d["origin"].get("via") == "フォルダー"
        if fold:
            results = self._fold_quotes(results)
        self.last_threaded = 0
        self.last_series = 0
        if thread:
            results = self._thread(results, loose)
        self.last_total = len(results)
        self.last_under = 0
        for d in results:
            d["under"] = len(self.members(d)) - 1            # 下にたたんだ文書の数（テーマに、いっしょに入る分）
            self.last_under += d["under"]
        self.last_folded = sum(len(d.get("quoted_in", ())) for d in results)
        self.last_versions = sum(len(d.get("same_in", ())) for d in results)
        self._group(results, order, coll)
        return results[offset:offset + limit]

    @classmethod
    def members(cls, d):
        """代表の文書と、その下にたたんだ文書（やり取り・系列・版違い。入れ子も）。引用の重複（quoted_in）は、同じ文なので含めない。"""
        out = [d]
        for k in ("thread", "series", "same_in"):
            for x in d.get(k) or ():
                out += cls.members(x)
        return out

    def places(self, coll=None, depth=3):
        """フォルダー変換の文書の場所（container）を、上から depth 段までの形で、重ならないように並べる（絞り込みの選択肢）。"""
        out = set()
        q = "SELECT DISTINCT json_extract(origin, '$.container') AS c FROM docs WHERE origin LIKE '%\"via\": \"フォルダー\"%'" + (" AND coll=?" if coll else "")
        for (c,) in self.db.execute(q, (coll,) if coll else ()):
            parts = (c or "").split(" › ")
            for i in range(1, min(len(parts), depth) + 1):
                out.add(" › ".join(parts[:i]))
        return sorted(out)

    _RE_PREFIX = re.compile(r"^\s*((re|fw|fwd|返信|転送)\s*[:：]\s*|(re|fw|fwd)\s+)+", re.I)
    def _thread(self, results, loose=True):
        """メールを、やり取り（件名から Re:・Fwd: を除いたものが同じ。期間では分けない）ごとに 1 件にまとめる。
        代表は、いちばん強く一致したメール（強さが同じなら、古いほう）。ほかは「thread」に、日付順に入れる（消さない）。"""
        groups = {}
        for d in results:
            if d["kind"] != "メール" or d["is_att_hint"] or not d["title"] or d.get("placed"):
                continue
            subject = self._RE_PREFIX.sub("", d["title"])
            k = hs_text.loose(subject) if loose else re.sub(r"\s+", "", subject).lower()
            if k:
                groups.setdefault(k, []).append(d)

        gone = set()
        for ds in groups.values():
            if len(ds) < 2:
                continue
            ds.sort(key=lambda d: d["date"] or "")
            rep = min(ds, key=lambda d: (d["score"], d["date"] or ""))
            rep["thread"] = [d for d in ds if d is not rep]
            gone.update(id(d) for d in rep["thread"])
        self.last_threaded = len(gone)
        gone |= self._series(results, loose)
        return [d for d in results if id(d) not in gone]

    _RE_SERIES = [re.compile(p) for p in (
        r"[（(]\s*\d+\s*[）)]",                                  # (10)
        r"\d{4}\s*[年\-/._]\s*\d{1,2}\s*月?",                     # 2025年10月・2025-10
        r"第\s*\d+\s*[回号期次版章]", r"v\s*\d+(\.\d+)*", r"\d+(\.\d+)+",   # 第3回・v2・1.2.3
        r"\d+\s*[年月日号回]", r"\d+")]

    # 見出しの無い文書は、ファイル名（「名前.pdf」）が題になる。見出しのある文書と同じ系列になるように、元の拡張子は除く
    _RE_EXT = re.compile(r"\.(pdf|docx?|xlsx?|xlsm|pptx?|txt|html?|mhtml?|csv|json|eml|msg)\s*$", re.I)

    @classmethod
    def series_key(cls, title, loose=True, short=False):
        """題から、年月・連番・版の数字を除いたもの（同じ名前の系列かを見る鍵）。短すぎるものは、空（まとめない）。
        loose は、記号と空白の違いも無視する（先に取り除くので、区切りの書き方が違っても、同じ鍵になる）。"""
        title = cls._RE_EXT.sub("", hs_text.normalize(title or ""))
        t = hs_text.loose(title) if loose else title
        for rx in cls._RE_SERIES:
            t = rx.sub("" if loose else " ", t)
        t = re.sub(r"[\s_\-・.,、。:：()（）\[\]【】]+", "", t)
        return t if len(t) >= 3 or short else ""

    def _series(self, results, loose=True):
        """メール以外の文書を、同じ名前の系列（題から年月・連番・版を除いたものが同じ。種類と文書の集まりも同じ）ごとに 1 件にまとめる。
        代表は、いちばん新しい文書。ほかは「series」に、新しい順に入れる（消さない）。"""
        groups = {}
        for d in results:
            if d["kind"] in ("メール", "フォルダー") or d["is_att_hint"] or d.get("placed"):
                continue
            k = self.series_key(d["title"], loose)
            if k:
                groups.setdefault((d["coll"], d["kind"], k), []).append(d)
        gone = set()
        for ds in groups.values():
            if len(ds) < 2:
                continue
            ds.sort(key=lambda d: (d["date"] or "", d["rel"]), reverse=True)
            rep = ds[0]
            rep["series"] = ds[1:]
            gone.update(id(d) for d in ds[1:])
        self.last_series = len(gone)
        return gone

    @classmethod
    def _fold_quotes(cls, results):
        """メールの引用の重複と、メール以外の文書の版違い（名前と、一致した行が同じ）の重複をまとめる。引用のほうは下の説明のとおり。版違いは、いちばん新しい版を代表にして、ほかを「same_in」に入れる。
        メールの引用の重複をまとめる。一致した行が「> 」の引用で、同じ行が別のメールにもあるとき、引用のほうは、代表（引用でない元のメール。
        無ければいちばん古いメール）の「quoted_in」に入れ、一覧からは外す（文書は消さない。画面で、開いて見られる）。"""
        groups = {}
        for d in results:
            if d["key"] and not d["is_att_hint"] and not d.get("placed"):
                groups.setdefault(d["key"], []).append(d)
        folded = set()
        for key, ds in groups.items():
            if len(ds) < 2:
                continue
            rep = min(ds, key=lambda d: (d["quoted"], d["date"] or "9999"))
            for d in ds:
                if d is not rep and d["quoted"]:
                    rep.setdefault("quoted_in", []).append(d)
                    folded.add(id(d))
        # 版違いの重複: メール以外の文書で、一致した行が同じものを、いちばん新しい版の下にまとめる（引用のものは、上で処理済み）
        vgroups = {}
        for d in results:
            vk = d["key"] or ("h:" + d["hkey"] if d.get("hkey") else "")
            if id(d) not in folded and vk and not d["quoted"] and not d["is_att_hint"] and d["kind"] != "メール" and not d.get("placed"):
                # 版違いと言えるのは、名前（番号・日付を除く）も同じもの。どの文書にもある行（分類のリンクなど）で、別の文書をまとめない
                vgroups.setdefault((vk, cls.series_key(d["title"], short=True) or d["title"]), []).append(d)
        for ds in vgroups.values():
            if len(ds) < 2:
                continue
            rep = max(ds, key=lambda d: (d["date"] or "", d["rel"]))
            for d in ds:
                if d is not rep:
                    rep.setdefault("same_in", []).append(d)
                    folded.add(id(d))
        out = [d for d in results if id(d) not in folded]
        for d in out:
            for k in ("quoted_in", "same_in"):
                if k in d:
                    d[k].sort(key=lambda x: x["date"] or "", reverse=(k == "same_in"))
        return out

    @staticmethod
    def _family(rel):
        """(家族の名前, 添付か)。メールの添付（…_attachments/）・zip の中（…_files/）は、親（メール・zip の目次）の名前の家族。"""
        low = rel.replace("\\", "/")
        for mark in ("_attachments/", "_files/"):
            i = low.find(mark)
            if i >= 0:
                return low[:i].lower(), True
        return (low[:-3] if low.lower().endswith(".md") else low).lower(), False

    def _group(self, results, order, coll):
        """元文書と、その添付文書を、続けて並べる（元文書が先、添付は名前順）。家族の並びは、親の日付（新しい順・古い順）か、家族でいちばん強い一致の順。
        添付だけが並ぶ（親が結果にない）ときも、親の日付で並べる（添付の日付は、変換した日になりやすいため）。"""
        if not results:
            return
        parent_date = {}
        for r in self.db.execute("SELECT rel, date FROM docs" + (" WHERE coll=?" if coll else ""), [coll] if coll else []):
            f, att = self._family(r["rel"])
            if not att:
                parent_date[f] = r["date"] or ""
        for d in results:
            if d["origin"].get("via") == "フォルダー":                    # フォルダーの中身は、元文書。1 件ずつ、自分の日付・強さで並べる（階層は、出典に持たせ、画面の「階層で表示」で木にする）
                d["_fam"], d["is_att"] = "\x01" + d["rel"].lower(), False
            else:
                d["_fam"], d["is_att"] = self._family(d["rel"])
            d["_fd"] = parent_date.get(d["_fam"], d["date"] or "")
        results.sort(key=lambda d: (d["is_att"], d["rel"]))                   # 家族の中: 元文書が先、添付は名前順
        results.sort(key=lambda d: d["_fam"])
        if order == "newest":
            results.sort(key=lambda d: d["_fd"], reverse=True)
        elif order == "oldest":
            results.sort(key=lambda d: d["_fd"])
        else:                                                                   # 関連の強さ: 家族でいちばん強い一致の順（bm25 は小さいほど強い）
            best = {}
            for d in results:
                best[d["_fam"]] = min(best.get(d["_fam"], d["score"]), d["score"])
            results.sort(key=lambda d: best[d["_fam"]])
        for d in results:
            d.pop("_fam", None); d.pop("_fd", None)

    @staticmethod
    def _result(r, shown):
        return {"doc_id": r["doc_id"], "coll": r["coll"], "path": r["path"], "rel": r["rel"], "kind": r["kind"], "title": r["title"], "date": r["date"],
                "from": r["mail_from"], "has_attach": bool(r["has_attach"]), "unsearchable": bool(r["unsearchable"]),
                "origin": json.loads(r["origin"] or "{}"), "att_total": len(json.loads(r["attachments"] or "[]")),
                "att_no_md": sum(1 for x in json.loads(r["attachments"] or "[]") if not x.get("md")), "heading": r["heading"], "line": r["line"],
                "snippet": snippet(r["text"], shown), "score": r["score"], **hit_line(r["text"], shown),
                "is_att_hint": ("_attachments/" in r["rel"].replace("\\", "/") or "_files/" in r["rel"].replace("\\", "/")) and '"via": "フォルダー"' not in (r["origin"] or "")}

    def get_doc(self, doc_id):
        r = self.db.execute("SELECT * FROM docs WHERE id=?", (doc_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        for k in ("origin", "notes", "attachments"):
            d[k] = json.loads(d[k] or "null")
        return d


_VER = re.compile(r"v?\d+(?:\.\d+)+")


def hit_line(text, words):
    """語のある本文の行が、引用（「>」で始まる）か、と、その行の中身の鍵（引用の印・空白・大小を除いたもの）。
    題（#）・メールの先頭（- **差出人** …）・表の行は飛ばす。語が無ければ、鍵は空。"""
    ws = [hs_text.normalize(w) for w in words if w]
    if not text or not ws:
        return {"quoted": False, "key": "", "hkey": ""}
    hkey = ""
    for line in hs_text.drop_link_targets(text).split("\n"):
        t = line.lstrip()
        if t.startswith("#") and not hkey and any(w in hs_text.normalize(line) for w in ws):
            k = "".join(hs_text.normalize(line.lstrip("# \t")).split())
            hkey = _VER.sub("#", k) if len(k) >= 12 else ""          # 見出しだけに語があるとき用の鍵（版の番号は、無視する）
        if t.startswith("#") or t.startswith("- **") or t.startswith("|"):
            continue
        flat = hs_text.normalize(line)
        if any(w in flat for w in ws):
            key = "".join(hs_text.normalize(line.lstrip("> \t").replace(">", "")).split())
            return {"quoted": t.startswith(">"), "key": key if len(key) >= 12 else "", "hkey": hkey}
    return {"quoted": False, "key": "", "hkey": hkey}


def snippet(text, words, width=60):
    """区画の本文から、最初に見つかった語の前後を切り出す（語は、正規化して探す。全角半角・大小は区別しない）。"""
    text = hs_text.drop_link_targets(text)
    if not text:
        return ""
    norm, idx = [], []
    for i, ch in enumerate(text):
        n = hs_text.normalize(ch)
        norm.append(n)
        idx.extend([i] * len(n))
    flat = "".join(norm)
    best = None
    for w in words:
        k = flat.find(hs_text.normalize(w))
        if k >= 0 and (best is None or k < best[0]):
            best = (k, len(hs_text.normalize(w)))
    if best is None:
        s = " ".join(text.split())
        return s[:width * 2]
    a, b = idx[best[0]], idx[min(best[0] + best[1] - 1, len(idx) - 1)] + 1
    lo, hi = max(0, a - width), min(len(text), b + width)
    return ("…" if lo else "") + " ".join(text[lo:hi].split()) + ("…" if hi < len(text) else "")
