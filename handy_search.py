"""Handy Index（Windows）: Handy Convert で Markdown にした文書・メール・添付を、まとめて全文検索する。

使い方:
    HandyIndex.exe

画面は Edge の WebView2。索引と検索の中核は hs_index.py（画面に依存しない）。共通部品は handy_core。
通信しない。索引は %APPDATA%\\HandyIndex\\ に置く。対象のフォルダーには、何も書かない。
索引の更新は別スレッドで動かし、進み具合は画面が poll_update() で取りに来る（ワーカーから画面の部品を触らない）。
"""
import html
import json
import os
import subprocess
import sys
import threading

from handy_core import dialogs, runtime

import applog
import hs_cli
import hs_index
import hs_query
import hs_refresh
import hs_source
import hs_theme
import hs_text
import otherapp
import winplace

APP_NAME = "Handy Index"
APP_VERSION = "0.1.1"
try:
    from hs_build import BUILD_DATE          # build.cmd が、ビルドのときに書く
except ImportError:
    BUILD_DATE = "開発中"
APP_TITLE = "%s v%s" % (APP_NAME, APP_VERSION)
APP_DIR = "HandyIndex"
REPO_URL = "https://github.com/prismpepe/handy-index"


def _migrate_old_dir():
    """名前を Handy Search から Handy Index に変えたので、これまでの設定・索引のフォルダーを、新しい名前へ移す（新しい側が無いときだけ）。"""
    base = os.environ.get("APPDATA") or ""
    old, new = os.path.join(base, "HandySearch"), os.path.join(base, APP_DIR)
    try:
        if base and os.path.isdir(old) and not os.path.exists(new):
            os.rename(old, new)
    except OSError:
        pass                                  # 古い版が動いていて移せないときは、新しい名前で作り直す


_migrate_old_dir()

settings = runtime.Settings(APP_DIR)
applog.configure(os.path.join(os.path.dirname(settings.path()), "HandyIndex.log"), True)


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def db_path():
    return os.path.join(os.path.dirname(settings.path()), "index.db")


def _here():
    return os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))


def _exe_candidates(name):
    """ほかの Handy アプリを探す場所: 自分と同じフォルダー、並びのフォルダー（…\\MarkdownEditor\\MarkdownEditor.exe とその dist）、1 つ上、開発の並び。"""
    return otherapp.candidates(name, _here())


APPS = {"viewer_path": ("MarkdownViewer.exe", "Handy Markdown Viewer"), "editor_path": ("MarkdownEditor.exe", "Handy Markdown Editor"),
        "convert_path": ("HandyConvert.exe", "Handy Convert")}


class Api:
    def __init__(self, index=None):
        self._window = None
        self._index = index
        self._lock = threading.Lock()
        self._upd = {"running": False, "coll": "", "done": 0, "total": 0, "path": "", "stats": None, "error": "", "cancel": False, "phase": ""}
        self._pending = {}                        # テーマに影響があるので、更新を待っている登録フォルダー（名前 → 調べた結果）

    # ---- 索引（画面から呼ぶたびに、同じ接続を使う。SQLite は、スレッドをまたいで使う） ----
    @property
    def idx(self):
        if self._index is None:
            self._index = hs_index.Index(db_path())
        return self._index

    def _prefs(self):
        return settings.load().get("prefs", {})

    def set_prefs(self, prefs):
        if isinstance(prefs, dict):
            data = settings.load()
            merged = dict(data.get("prefs", {}))
            merged.update({k: v for k, v in prefs.items() if isinstance(k, str) and isinstance(v, (str, int, bool))})
            data["prefs"] = merged
            settings.save(data)
        return True

    # ---- 状態・コレクション ----
    def get_state(self):
        colls = []
        for name, roots in self.idx.collections().items():
            gone = bool(self.idx.missing_roots(name))
            colls.append({"name": name, "roots": roots, "unavailable": gone, "pending": not gone and name in self._pending, **self.idx.stats(name)})
        return {"version": APP_VERSION, "collections": colls, "prefs": self._prefs(), "update": self.poll_update(),
                "kinds": [r[0] for r in self.idx.db.execute("SELECT DISTINCT kind FROM docs ORDER BY kind")]}

    def get_places(self, coll):
        """絞り込みの「場所」の選択肢（フォルダー変換の階層。上から 3 段まで）。"""
        return self.idx.places(coll or None)

    def pick_folder(self):
        return {"path": dialogs.pick_folder(None) or ""}

    def add_collection(self, name, roots):
        name = " ".join(str(name or "").split())
        roots = [os.path.abspath(str(r)) for r in (roots or []) if os.path.isdir(str(r))]
        if not name:
            return {"error": "名前を入力してください。"}
        if not roots:
            return {"error": "フォルダーを選んでください。"}
        self.idx.set_collection(name, roots)
        applog.log("コレクションを保存: %s %s" % (name, roots))
        return {"ok": True, "name": name}

    def wipe_themes(self, coll):
        """この対象の、テーマをすべて消す（索引・ファイル・伏せ字の設定は、そのまま）。"""
        self.th.drop_themes(str(coll))
        applog.log("テーマをすべて消しました: %s" % coll)
        return {"ok": True}

    def reset_collection(self, name, drop_themes=False, remove=()):
        """索引を捨てて、同じ場所から作り直す（ファイルは消えない）。テーマは、drop_themes のときだけ消す。
        フォルダーを開けないときは、何もしない（読み直せないので）。"""
        name = str(name)
        roots = self.idx.collections().get(name)
        if roots is None:
            return {"error": "登録したフォルダーがありません。"}
        if self._upd.get("running"):
            return {"error": "索引を更新中です。終わってから、もう一度、押してください。"}
        if self.idx.missing_roots(name):
            return {"error": "フォルダーを開けないため、作り直せません。"}
        self.th.remember(name)
        added = [] if drop_themes else self.idx.changes(name)["added"]        # 作り直す前に、新しく現れた文書を控える（名前の変化を追うため）
        self.idx.delete_collection(name)
        if drop_themes:
            self.th.drop_themes(name)
        self.idx.set_collection(name, roots)
        applog.log("索引を作り直します: %s%s" % (name, "（テーマも消しました）" if drop_themes else ""))
        return self._start_update(name, added, remove)

    def reset_all(self):
        """このアプリのデータ（すべての対象の索引と、すべてのテーマ）を消す。ファイルは消えない。設定（ウィンドウの位置など）は、残す。"""
        if self._upd.get("running"):
            return {"error": "索引を更新中です。終わってから、もう一度、押してください。"}
        for name in list(self.idx.collections()):
            self.idx.delete_collection(name)
            self.th.drop_coll(name)
        applog.log("すべてのデータを消しました")
        return {"ok": True}

    def collection_themes(self, name):
        """この対象の、テーマの規模（対象から外すとき、消える数を知らせるため）。"""
        return self.th.summary(str(name))

    def remove_collection(self, name, drop_themes=True):
        """対象から外す。索引と、この対象のテーマ（抜粋を含む）を消す（ファイルは消えない）。テーマは、文書の名前で覚えているので、
        対象を外したあとに残すと、同じ名前で足し直したとき、行き先の無い抜粋が戻る。索引の作り直し（更新）では、テーマは残る。"""
        self.idx.delete_collection(str(name))
        if drop_themes:
            self.th.drop_coll(str(name))
            applog.log("対象を外し、テーマも消しました: %s" % name)
        return {"ok": True}

    # ---- フォルダーの変化を調べる（索引は書き換えない） ----
    def _check(self, idx, th, name):
        if idx.missing_roots(name):
            self._pending.pop(name, None)
            return {"unavailable": True}
        th.remember(name)
        ch = idx.changes(name)
        rewritten, removed = set(ch["changed"]) | set(ch["added"]), set(ch["removed"])
        cache = {}

        def lookup(rel):
            if rel not in cache:
                if rel in rewritten:
                    try:
                        cache[rel] = idx.parse_sections(ch["paths"][rel])
                    except OSError:
                        cache[rel] = th._db_sections(name, rel)
                else:
                    cache[rel] = None if rel in removed else th._db_sections(name, rel)
            return cache[rel]

        imp = th.impact(name, lookup, ch["added"])
        out = {"added": len(ch["added"]), "changed": len(ch["changed"]), "removed": len(ch["removed"]), "moved": imp["moved"], "lost": imp["lost"],
               "impact": bool(imp["moved"] or imp["lost"]), "new": ch["added"]}
        if out["impact"]:
            self._pending[name] = out
        else:
            self._pending.pop(name, None)
        return out

    def check(self, name):
        name = str(name)
        if name not in self.idx.collections():
            return {"error": "登録したフォルダーがありません。"}
        if self._upd.get("running"):
            return {"busy": True}
        return self._check(self.idx, self.th, name)

    def relocate(self, name, path, sure=False):
        """登録したフォルダーの場所を指定し直す。テーマは引き継ぐ（文書の場所は、フォルダーからの相対で覚えているので）。"""
        name, path = str(name), os.path.abspath(str(path or ""))
        if name not in self.idx.collections():
            return {"error": "登録したフォルダーがありません。"}
        if self._upd.get("running"):
            return {"error": "索引を更新中です。終わってから、もう一度、押してください。"}
        if not os.path.isdir(path):
            return {"error": "フォルダーを選んでください。"}
        old = self.idx.collections()[name]
        self.idx.set_collection(name, [path])
        docs = self.idx.stats(name)["docs"]
        if not sure and docs and len(self.idx.changes(name)["removed"]) == docs:
            self.idx.set_collection(name, old)
            return {"confirm": "選んだフォルダーには、これまで登録していた文書が 1 件もありません。このフォルダーでよいですか。"}
        applog.log("フォルダーの場所を指定し直しました: %s %s" % (name, path))
        return {"ok": True}

    # ---- 索引の更新（別スレッド）----
    def update_index(self, name, accept=False, remove=()):
        """テーマに影響があるときは、accept が無ければ更新せず、影響を返す。remove は、元の場所がなくなる項目のうち、取り除くもの。"""
        name = str(name)
        if name not in self.idx.collections():
            return {"error": "登録したフォルダーがありません。"}
        if self._upd["running"]:
            return {"error": "索引を更新中です。"}
        c = self._check(self.idx, self.th, name)
        if c.get("unavailable"):
            return {"error": "フォルダーを開けないため、更新していません。"}
        if c.get("impact") and not accept:
            return {"impact": c}
        return self._start_update(name, c["new"], remove)

    def _start_update(self, name, added, remove):
        with self._lock:
            if self._upd["running"]:
                return {"error": "索引を更新中です。"}
            self._upd.update(running=True, coll=name, done=0, total=0, path="", stats=None, error="", cancel=False, phase="")
        threading.Thread(target=self._update_worker, args=(name, list(added), list(remove or [])), daemon=True).start()
        return {"ok": True}

    def _open_index(self):
        """別スレッドでは、別の接続を使う（SQLite の接続は、同時に使わない）。"""
        return hs_index.Index(db_path()) if self._index is None or self._index.path != ":memory:" else self._index

    def _do_update(self, idx, name, added, remove, progress=None):
        """索引を更新して、テーマの項目の場所を合わせる。"""
        stats = idx.update(name, progress=progress, cancel=lambda: self._upd["cancel"])
        if not stats.get("cancelled") and not stats.get("unavailable"):
            hs_theme.Themes(idx).reconcile(name, added, remove)
            self._pending.pop(name, None)
            with idx.db:
                idx.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, '1')", ("built:" + name,))
        return stats

    def _update_worker(self, name, added, remove):
        try:
            idx = self._open_index()

            def progress(done, total, path):
                self._upd.update(done=done, total=total, path=path)
            stats = self._do_update(idx, name, added, remove, progress)
            self._upd["stats"] = stats
            applog.log("索引を更新: %s %s" % (name, stats))
            if idx is not self._index:
                idx.close()
        except Exception as e:
            applog.log("索引の更新に失敗: %s: %s" % (type(e).__name__, e))
            self._upd["error"] = "索引を更新できませんでした（%s: %s）" % (type(e).__name__, e)
        finally:
            self._upd["running"] = False

    def auto_update(self):
        """起動時に、いちど索引を作った対象を、差分で更新する。テーマに影響があるもの・フォルダーを開けないものは、何も書き換えない。"""
        names = [n for n in self.idx.collections() if self.idx.db.execute("SELECT 1 FROM meta WHERE k=?", ("built:" + n,)).fetchone()]
        with self._lock:
            if self._upd["running"] or not names:
                return {"started": False}
            self._upd.update(running=True, coll=names[0], done=0, total=0, path="", stats=None, error="", cancel=False, phase="")
        threading.Thread(target=self._auto_worker, args=(names,), daemon=True).start()
        return {"started": True}

    def _auto_worker(self, names):
        try:
            for n in names:
                self._upd.update(coll=n, done=0, total=0)
                idx = self._open_index()
                c = self._check(idx, hs_theme.Themes(idx), n)
                if not c.get("unavailable") and not c.get("impact"):
                    self._upd["stats"] = self._do_update(idx, n, c["new"], [], lambda d, t, p: self._upd.update(done=d, total=t, path=p))
                if idx is not self._index:
                    idx.close()
        except Exception as e:
            applog.log("自動更新に失敗: %s: %s" % (type(e).__name__, e))
            self._upd["error"] = "索引を更新できませんでした（%s）" % e
        finally:
            self._upd["running"] = False

    # ---- 差し替えの反映（Handy Convert を呼び出す）----
    def find_changes(self, name):
        roots = self.idx.collections().get(str(name))
        if roots is None:
            return {"error": "登録したフォルダーがありません。"}
        ch = hs_refresh.find_changes(roots)
        return {"changes": ch, "pairs": sum(len(c["pairs"]) for c in ch), "undecided": sum(len(c["undecided"]) for c in ch)}

    def _convert_exe(self):
        pref = self._prefs().get("convert_path")
        cands = ([pref] if pref else []) + _exe_candidates("HandyConvert.exe")
        return next((c for c in cands if c and os.path.isfile(c)), "")

    def apply_changes(self, name):
        with self._lock:
            if self._upd["running"]:
                return {"error": "索引を更新中です。"}
            exe = self._convert_exe()
            if not exe:
                return {"error": "Handy Convert（HandyConvert.exe）が見つかりません。Search と同じフォルダーに置くか、設定で場所を指定してください。"}
            self._upd.update(running=True, coll=str(name), done=0, total=0, path="", stats=None, error="", cancel=False, phase="反映")
        threading.Thread(target=self._apply_worker, args=(str(name), exe), daemon=True).start()
        return {"ok": True}

    def _apply_worker(self, name, exe):
        import tempfile
        try:
            ch = hs_refresh.find_changes(self.idx.collections().get(name, []))
            jobs = [{"index_md": c["index_md"], "old": o, "new": n} for c in ch for o, n in c["pairs"]]
            undecided = sum(len(c["undecided"]) for c in ch)
            self._upd["total"] = len(jobs)
            applied = failed = 0
            for k in range(0, len(jobs), 20):                    # 20 件ずつ。進み具合を出すため
                if self._upd["cancel"]:
                    break
                self._upd.update(done=k, path=jobs[k]["new"])
                tmp = tempfile.mkdtemp(prefix="hs_job_")
                jf, rep = os.path.join(tmp, "job.json"), os.path.join(tmp, "r.json")
                with open(jf, "w", encoding="utf-8") as f:
                    json.dump(jobs[k:k + 20], f, ensure_ascii=False)
                subprocess.run([exe, "--replace-job", jf, "--report", rep], timeout=3600, creationflags=0x08000000)
                try:
                    with open(rep, encoding="utf-8") as f:
                        r = json.load(f)
                    applied += sum(1 for a in r.get("applied", []) if a.get("parent"))
                    failed += len(r.get("failed", [])) + sum(1 for a in r.get("applied", []) if not a.get("parent"))
                except (OSError, ValueError):
                    failed += len(jobs[k:k + 20])
            self._upd["done"] = len(jobs)
            self._upd.update(phase="索引", path="")
            idx = self._open_index()
            c = self._check(idx, hs_theme.Themes(idx), name)
            if c.get("unavailable") or c.get("impact"):            # テーマに影響があれば、索引は更新せず、設定画面で確認してもらう
                stats = {"added": 0, "updated": 0, "unchanged": 0, "removed": 0, "waiting": True}
            else:
                stats = self._do_update(idx, name, c["new"], [])
            if idx is not self._index:
                idx.close()
            stats.update(refreshed=applied, refresh_failed=failed, refresh_undecided=undecided)
            self._upd["stats"] = stats
            applog.log("差し替えを反映: %s %s" % (name, stats))
        except Exception as e:
            applog.log("差し替えの反映に失敗: %s: %s" % (type(e).__name__, e))
            self._upd["error"] = "差し替えを反映できませんでした（%s: %s）" % (type(e).__name__, e)
        finally:
            self._upd["running"] = False

    def cancel_update(self):
        self._upd["cancel"] = True
        return True

    def poll_update(self):
        return dict(self._upd)

    # ---- 検索 ----
    def _run_search(self, p, limit=200, offset=0):
        return self.idx.search(
            str(p.get("q") or ""), coll=p.get("coll") or None, kinds=p.get("kinds") or None,
            date_from=p.get("date_from") or None, date_to=p.get("date_to") or None, sender=p.get("sender") or None,
            scope=("none" if not (p.get("main") or p.get("attach")) else "main" if not p.get("attach") else "attach" if not p.get("main") else None), unsearchable_only=bool(p.get("unsearchable")),
            folder=p.get("folder") or None, place=p.get("place") or None, order=p.get("order") or "relevance", limit=limit, regex=bool(p.get("regex")), case=bool(p.get("case")), offset=offset,
            fold=p.get("fold") is not False, thread=bool(p.get("thread")), loose=p.get("loose") is not False, tree=bool(p.get("tree")))

    def search(self, params):
        p = params if isinstance(params, dict) else {}
        try:
            results = self._run_search(p, 200, max(0, int(p.get("offset") or 0)))
        except hs_query.QueryError as e:
            return {"error": str(e)}
        except Exception as e:
            applog.log("検索に失敗: %s: %s" % (type(e).__name__, e))
            return {"error": "検索できませんでした（%s: %s）" % (type(e).__name__, e)}
        words = [] if p.get("regex") else (hs_query.parse(str(p.get("q") or ""))[1] if p.get("q") else [])
        return {"results": results, "words": words, "count": len(results), "total": self.idx.last_total, "under": getattr(self.idx, "last_under", 0), "folded": getattr(self.idx, "last_folded", 0), "versions": getattr(self.idx, "last_versions", 0), "threaded": getattr(self.idx, "last_threaded", 0), "series": getattr(self.idx, "last_series", 0)}

    def theme_add_search(self, coll, theme, category, params, excluded=None, with_thread=True):
        """いまの検索の結果すべて（画面に出ていない分も）を、テーマに足す。外したもの（excluded: 文書の id）は除く。
        代表の下にたたんだ文書（やり取り・系列・版違い。with_thread）も、足す。代表を外したら、下の文書も足さない。
        引用の重複でたたんだメールは、足さない（同じ文なので）。"""
        p = dict(params) if isinstance(params, dict) else {}
        p["coll"] = coll
        try:
            results = self._run_search(p, 1000000, 0)
        except hs_query.QueryError as e:
            return {"error": str(e)}
        ex = {int(x) for x in (excluded or [])}
        rows, seen = [], set()
        for d in results:
            if d["doc_id"] in ex:
                continue
            for x in (hs_index.Index.members(d) if with_thread else [d]):
                if x["doc_id"] in ex or x["doc_id"] in seen:
                    continue
                seen.add(x["doc_id"])
                rows.append((x["rel"], x["line"], x["heading"] or ""))
        if not rows:
            return {"error": "足す文書がありません。"}
        try:
            added, dup = self.th.add_clips(coll, theme, category, rows, words=([] if p.get("regex") or not p.get("q") else hs_query.parse(str(p.get("q")))[1]))
        except ValueError as e:
            return {"error": str(e)}
        return {"added": added, "dup": dup, "note": "「%s」に %d か所を足しました%s。" % (theme, added, "（%d か所は、もう入っていました）" % dup if dup else "")}

    _IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
    _IMG_MD = None

    def _images_of(self, d, text, limit=12, max_bytes=3 * 1024 * 1024):
        """詳細に出す画像（埋め込み: 区画の本文にある ![](…)、添付: メールの添付の表にある画像）。表示のためだけに、データ URI にして返す（Markdown には、何も書かない）。"""
        import base64
        import mimetypes
        import re as _re
        from urllib.parse import unquote
        if Api._IMG_MD is None:
            Api._IMG_MD = _re.compile(r"!\[([^\]]*)\]\((<[^>]*>|[^)\s]*)(?:\s+\"[^\"]*\")?\)")
        base = os.path.dirname(d["path"])
        found, seen = [], set()

        def add(kind, name, target):
            t = unquote((target or "").strip().strip("<>").replace("\\", "/"))
            if not t or _re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", t) and not _re.match(r"^[a-zA-Z]:/", t):
                return                                                     # http: data: など
            p = os.path.normpath(os.path.join(base, t))
            if p.lower() in seen or not p.lower().endswith(Api._IMG_EXT) or not os.path.isfile(p):
                return
            seen.add(p.lower())
            found.append({"kind": kind, "name": name or os.path.basename(p), "path": p})
        for m in Api._IMG_MD.finditer(text or ""):
            add("embedded", m.group(1), m.group(2))
        for a in (d.get("attachments") or []):
            add("attachment", a.get("name"), a.get("orig"))
        out = []
        for it in found[:limit]:
            try:
                if os.path.getsize(it["path"]) > max_bytes:
                    it["src"] = ""
                else:
                    with open(it["path"], "rb") as f:
                        it["src"] = "data:%s;base64,%s" % (mimetypes.guess_type(it["path"])[0] or "image/png", base64.b64encode(f.read()).decode("ascii"))
            except OSError:
                continue
            out.append(it)
        return {"items": out, "more": max(0, len(found) - limit)}

    def open_image(self, path):
        """詳細の画像を、関連づけられたアプリで開く（画像のファイルだけ）。"""
        if isinstance(path, str) and path.lower().endswith(Api._IMG_EXT) and os.path.isfile(path):
            os.startfile(path)
            return {"ok": True}
        return {"error": "画像のファイルがありません。"}

    def get_detail(self, doc_id, line=None, words=None, regex=None, case=False):
        """選んだ結果の、区画の本文（語に印を付けた HTML）と、出典・注意・添付。"""
        d = self.idx.get_doc(int(doc_id))
        if not d:
            return {"error": "索引にありません。"}
        row = self.idx.db.execute(
            "SELECT heading, line, text FROM sec WHERE doc_id=? AND line<=? ORDER BY line DESC LIMIT 1", (d["id"], int(line or 1))).fetchone()
        if row is None:
            row = self.idx.db.execute("SELECT heading, line, text FROM sec WHERE doc_id=? ORDER BY ord LIMIT 1", (d["id"],)).fetchone()
        text = row["text"] if row else ""
        orig, how = hs_source.original_of(d["path"], d["origin"])
        return {"title": d["title"], "path": d["path"], "kind": d["kind"], "date": d["date"], "origin": d["origin"] or {}, "notes": d["notes"] or [],
                "heading": row["heading"] if row else "", "line": row["line"] if row else 1, "html": _mark_re(text, regex, case) if regex else _mark(text, words or []),
                "images": self._images_of(d, text), "original": orig or "", "original_how": how, "unsearchable": bool(d["unsearchable"]),
                "from": d["mail_from"] or "", "attachments": d["attachments"] or []}

    # ---- テーマ（対象 › カテゴリー › テーマ › 抜粋） ----
    @property
    def th(self):
        if getattr(self, "_th", None) is None or self._th.idx is not self.idx:
            self._th = hs_theme.Themes(self.idx)
        return self._th

    def theme_list(self, coll):
        return {"themes": self.th.themes(coll), "mask": self.th.get_mask(coll)}

    def theme_add(self, coll, theme, category, doc_id, line, words=None):
        """いま開いている区画を、テーマに足す（テーマが無ければ作る）。"""
        d = self.idx.get_doc(int(doc_id))
        if not d:
            return {"error": "索引にありません。"}
        row = self.idx.db.execute("SELECT heading, line FROM sec WHERE doc_id=? AND line<=? ORDER BY line DESC LIMIT 1", (d["id"], int(line or 1))).fetchone()
        try:
            tid, added = self.th.add_clip(coll or d["coll"], theme, category, d["rel"], row["line"] if row else 1, row["heading"] if row else "", words=[str(w) for w in (words or [])])
        except ValueError as e:
            return {"error": str(e)}
        return {"theme_id": tid, "added": added, "note": ("「%s」に足しました。" if added else "「%s」には、もう入っています。") % theme}

    def theme_create(self, coll, theme, category=""):
        try:
            return {"theme_id": self.th.create_theme(coll, theme, category)}
        except ValueError as e:
            return {"error": str(e)}

    def theme_move(self, clip_ids, to_theme_id, copy=False):
        n = self.th.move_clips([int(x) for x in (clip_ids or [])], int(to_theme_id), bool(copy))
        return {"n": n, "note": "%d か所を%sました。" % (n, "コピーし" if copy else "移し")}

    def theme_remove_clips(self, clip_ids):
        for x in clip_ids or []:
            self.th.remove_clip(int(x))
        return {}

    def theme_remove_clip(self, clip_id):
        self.th.remove_clip(int(clip_id))
        return {}

    def theme_rename(self, theme_id, name, category=None):
        try:
            self.th.rename_theme(int(theme_id), name, category)
        except ValueError as e:
            return {"error": str(e)}
        return {}

    def theme_delete(self, theme_id):
        self.th.delete_theme(int(theme_id))
        return {}

    def theme_delete_category(self, coll, category):
        return {"n": self.th.delete_category(str(coll), str(category))}

    def theme_rename_category(self, coll, old, new):
        try:
            self.th.rename_category(str(coll), str(old), str(new))
        except ValueError as e:
            return {"error": str(e)}
        return {}

    # ---- 伏せ字の語のファイル（アプリは場所だけを覚え、書き出すたびに読む） ----
    def mask_info(self, coll):
        m = self.th.get_mask(str(coll))
        info = {"on": m["on"], "file": m.get("file", ""), "count": 0, "error": "", "legacy": len(m["words"])}
        if info["file"]:
            try:
                info["count"] = len(hs_theme.read_words(info["file"]))
            except ValueError as e:
                info["error"] = str(e)
        return info

    def mask_set(self, coll, on):
        self.th.set_mask(str(coll), bool(on))
        return self.mask_info(coll)

    def mask_pick(self, coll):
        import webview
        r = self._window.create_file_dialog(webview.OPEN_DIALOG, file_types=("テキスト・Markdown (*.txt;*.md)", "すべてのファイル (*.*)"))
        if r:
            try:
                hs_theme.read_words(r[0])
            except ValueError as e:
                return dict(self.mask_info(coll), error=str(e))
            self.th.set_mask(str(coll), True, file=r[0])
        return self.mask_info(coll)

    def mask_new(self, coll):
        """書き方の例（以前の版で入力した語があれば、その語）を入れたファイルを作る。保存できたら、アプリに残っていた語は消す。"""
        path = dialogs.pick_save(None, "伏せる語.md", "md")
        if not path:
            return self.mask_info(coll)
        old = self.th.get_mask(str(coll))["words"]
        lines = ["# 伏せる語=代わりの言葉（1 行に 1 つ。# の行は無視します）"]
        lines += ["%s=%s" % (a, b) for a, b in old] if old else ["# 山田太郎=Aさん", "# ○○マンション=当マンション"]
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(lines) + "\n")
        except OSError as e:
            return dict(self.mask_info(coll), error="保存できませんでした: %s" % e)
        self.th.set_mask(str(coll), True, words=[], file=path)
        return self.mask_info(coll)

    def mask_open(self, coll):
        path = self.th.get_mask(str(coll)).get("file", "")
        if not path or not os.path.isfile(path):
            return {"error": "伏せる語のファイルがありません。"}
        if path.lower().endswith((".md", ".markdown")):
            return self._launch("editor_path", "MarkdownEditor.exe", path, None, None)
        os.startfile(path)
        return {"ok": True}

    def mask_remove_file(self, coll):
        """ファイルの指定を外す（ファイルは消さない）。"""
        self.th.set_mask(str(coll), self.th.get_mask(str(coll))["on"], file="")
        return self.mask_info(coll)

    def mask_forget(self, coll):
        """以前の版で画面に入力してアプリに残っている語を、消す。"""
        self.th.set_mask(str(coll), self.th.get_mask(str(coll))["on"], words=[])
        return self.mask_info(coll)

    def theme_export(self, coll, scope, fmt, size, mask, clip="800", split=True, order="date"):
        """書き出す（画面に出すだけ。ファイルには、保存を押したときに書く）。伏せるかどうかは、この対象の設定として覚える。"""
        scope = scope if isinstance(scope, dict) else {}
        mask = mask if isinstance(mask, dict) else {}
        self.th.set_mask(coll, bool(mask.get("on")))
        try:
            return self.th.export(coll, scope, "draft" if fmt == "draft" else "ai", str(size or "16000"), self.th.get_mask(coll), str(clip or "800"), bool(split), order if order in ("date", "name", "added") else "date")
        except ValueError as e:
            return {"error": str(e)}
        except Exception as e:
            applog.log("書き出しに失敗: %s: %s" % (type(e).__name__, e))
            return {"error": "書き出せませんでした（%s: %s）" % (type(e).__name__, e)}

    def save_text(self, text, name):
        """書き出した文を、ファイルに保存する（名前を付けて保存の画面を出す）。"""
        path = dialogs.pick_save(None, str(name or "文書目録.md"), "md")
        if not path:
            return {"cancel": True}
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(str(text or ""))
        return {"path": path, "note": "保存しました: " + path}

    def skipped(self, coll=None):
        return self.idx.skipped(coll or None)

    # ---- 開く ----
    def _target(self, doc_id):
        d = self.idx.get_doc(int(doc_id))
        return d if d and os.path.exists(d["path"]) else None

    def open_original(self, doc_id):
        d = self._target(doc_id)
        if not d:
            return {"error": "ファイルがありません（移動・削除された可能性があります。索引を更新してください）。"}
        orig, how = hs_source.original_of(d["path"], d["origin"])
        if not orig:
            return {"error": "元の文書の場所が分かりません。Markdown を開きます。", "fallback": self.open_md(doc_id)}
        os.startfile(orig)
        return {"ok": True, "path": orig, "how": how}

    # ---- ほかのアプリの場所（自動で見つからないときは、利用者が指定できる）----
    def get_apps(self):
        out = []
        for key, (exe, label) in APPS.items():
            pref = self._prefs().get(key) or ""
            found = pref if (pref and os.path.isfile(pref)) else (next((c for c in _exe_candidates(exe) if os.path.isfile(c)), "") or "")
            out.append({"key": key, "exe": exe, "label": label, "pref": pref, "found": found, "bad_pref": bool(pref) and not os.path.isfile(pref)})
        return out

    def set_app_path(self, key, path):
        if key not in APPS:
            return {"error": "知らないアプリです。"}
        path = (path or "").strip().strip('"')
        if path and not (os.path.isfile(path) and path.lower().endswith(".exe")):
            return {"error": "その場所に、実行ファイル（.exe）がありません。"}
        self.set_prefs({key: path})
        return {"ok": True}

    def choose_app(self, key):
        """実行ファイルを選ぶ画面を出す（利用者が押したときだけ）。"""
        if key not in APPS or self._window is None:
            return {"error": "選べません。"}
        import webview
        r = self._window.create_file_dialog(webview.OPEN_DIALOG, file_types=("実行ファイル (*.exe)",))
        return {"path": r[0] if r else ""}

    def _launch(self, key, exe_name, path, line, find):
        pref = self._prefs().get(key)
        exe = pref if (pref and os.path.isfile(pref)) else next((c for c in _exe_candidates(exe_name) if os.path.isfile(c)), "")
        args = [path] + (["--line", str(int(line))] if line else []) + (["--find", find] if find else [])
        if exe and os.path.isfile(exe):
            subprocess.Popen([exe] + args)
            return {"ok": True, "via": exe}
        os.startfile(path)                                           # Viewer / Editor が見つからなければ、関連づけられたアプリで開く
        return {"ok": True, "via": "関連づけ", "note": "%s が見つからないので、関連づけられたアプリで開きました（アプリの場所は、「このアプリについて」で指定できます）。" % exe_name}

    def open_viewer(self, doc_id, line=None, find=None):
        d = self._target(doc_id)
        return self._launch("viewer_path", "MarkdownViewer.exe", d["path"], line, find) if d else {"error": "ファイルがありません。"}

    def open_editor(self, doc_id, line=None, find=None):
        d = self._target(doc_id)
        return self._launch("editor_path", "MarkdownEditor.exe", d["path"], line, find) if d else {"error": "ファイルがありません。"}

    def open_md(self, doc_id):
        d = self._target(doc_id)
        if not d:
            return {"error": "ファイルがありません。"}
        os.startfile(d["path"])
        return {"ok": True}

    def reveal(self, doc_id):
        d = self._target(doc_id)
        if not d:
            return {"error": "ファイルがありません。"}
        subprocess.Popen(["explorer", "/select,", os.path.normpath(d["path"])])
        return {"ok": True}

    def copy_text(self, text):
        from handy_core import clipboard
        return bool(clipboard.set_text(str(text or "")))

    def open_external(self, url):
        return runtime.open_external(url)


def _mark(text, words):
    """本文を HTML にして、検索の語（正規化して一致するもの）に <mark> を付ける。"""
    norm, idx = [], []
    for i, ch in enumerate(text):
        n = hs_text.normalize(ch)
        norm.append(n)
        idx.extend([i] * len(n))
    flat = "".join(norm)
    spans = []
    for w in words:
        nw = hs_text.normalize(w)
        if not nw:
            continue
        k = flat.find(nw)
        while k >= 0:
            spans.append((idx[k], idx[k + len(nw) - 1] + 1))
            k = flat.find(nw, k + len(nw))
    spans.sort()
    out, pos = [], 0
    for a, b in spans:
        if a < pos:
            if b > pos:
                out.append("<mark>%s</mark>" % html.escape(text[pos:b]))
                pos = b
            continue
        out.append(html.escape(text[pos:a]))
        out.append("<mark>%s</mark>" % html.escape(text[a:b]))
        pos = b
    out.append(html.escape(text[pos:]))
    return "".join(out)


def _mark_re(text, pattern, case=False):
    import re
    try:
        rx = re.compile(pattern, (0 if case else re.IGNORECASE) | re.MULTILINE)
    except re.error:
        return html.escape(text)
    out, pos = [], 0
    for m in rx.finditer(text):
        if m.end() == m.start():
            continue
        out += [html.escape(text[pos:m.start()]), "<mark>%s</mark>" % html.escape(m.group(0))]
        pos = m.end()
    out.append(html.escape(text[pos:]))
    return "".join(out)


def build_html():
    with open(resource_path("ui.html"), encoding="utf-8") as f:
        return f.read().replace("__APP_VERSION__", APP_VERSION).replace("__APP_NAME__", APP_NAME).replace("__BUILD_DATE__", BUILD_DATE)


def main():
    if hs_cli.wants_cli(sys.argv):                 # 画面を出さずに、検索の結果を JSON で返す
        sys.exit(hs_cli.main(sys.argv, lambda: Api().idx))
    runtime.set_dpi_mode()
    import webview
    geo = settings.load().get("window") or {}
    place = winplace.initial_placement(geo)
    applog.log("起動: %s / Python %s" % (APP_TITLE, sys.version.split()[0]))
    sys.excepthook = lambda t, v, tb: applog.log("未処理の例外: %s: %s" % (t.__name__, v))
    api = Api()
    window = webview.create_window(APP_TITLE, html=build_html(), js_api=api, min_size=(900, 600), **place)
    api._window = window
    window.events.loaded += lambda: winplace.restore(window, geo)
    window.events.closing += lambda: (applog.log("終了します"), winplace.save(window, settings))
    webview.start()


if __name__ == "__main__":
    main()
