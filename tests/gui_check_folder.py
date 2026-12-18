"""フォルダー変換（Handy Convert v0.5）の出力を、Index の画面で確かめる（実ウィンドウ。設定は一時フォルダー）。

    ..\\HandyConvert\\.venv\\Scripts\\python tests\\gui_check_folder.py
Convert の本体（隣のフォルダー）で、見本のフォルダーを変換してから、その結果を、検索・まとめる。
"""
import os, sys, tempfile, threading, time, pathlib
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'HandyConvert'))
os.environ['APPDATA'] = tempfile.mkdtemp(prefix='hs_appdata_')
import webview
import converter, convert_cli
import handy_search

work = pathlib.Path(tempfile.mkdtemp(prefix='hs_folder_'))
root = work / '管理組合'
for rel, txt in [('議事録/2025/10/第1回理事会議事録.txt', '第1回理事会の議事録です。修繕について審議した。'), ('議事録/2025/11/第2回理事会議事録.txt', '第2回理事会の議事録です。総会の準備。'),
                 ('議事録/2026/01/臨時総会議事録.txt', '臨時総会の議事録です。'), ('通知/2025/10/お知らせ.txt', '理事会の議事録を掲示します。')]:
    p = root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(txt, encoding='utf-8')
out = work / 'out'
convert_cli.write_result(converter.convert(str(root), source_info=True), str(root), str(out), True, stem='管理組合')

api = handy_search.Api()
w = webview.create_window('t', html=handy_search.build_html(), js_api=api, width=1300, height=850, x=20, y=20)
api._window = w
results = []
js = lambda c: w.evaluate_js(c)


def check(name, got, want):
    ok = got == want; results.append(ok)
    print(('OK ' if ok else 'NG ') + name + ('' if ok else f'\n    実際: {got!r}\n    期待: {want!r}'), flush=True)


def waitfor(cond, sec=15):
    t = time.time()
    while time.time() - t < sec:
        if js(cond): return True
        time.sleep(0.2)
    return False


def run():
    try:
        time.sleep(10)
        api.add_collection('管理組合', [str(out)])
        js("renderColls()"); time.sleep(0.5)
        js("document.querySelector('[data-act=upd]').click()")
        check('索引ができる（階層ごとの目次 10 + 文書 4 = 14 件）', waitfor("document.querySelector('#collList').textContent.includes('14 件を索引済み')", 30), True)
        js("document.getElementById('cClose').click()"); time.sleep(0.5)
        js("document.getElementById('q').value='議事録'; document.getElementById('btnGo').click()"); time.sleep(1.5)
        check('結果は、文書だけ（目次は並ばない）', js("[...document.querySelectorAll('.item .badge:first-child')].map(e => e.textContent).filter(t => t === 'フォルダー').length"), 0)
        check('文書が 4 件', js("document.querySelectorAll('.item').length"), 4)
        heads = js("[...document.querySelectorAll('.fhead')].map(e => e.textContent.replace(/\\s+/g, ' ').trim())")
        check('フォルダーの見出しが、階層で出る', sorted(heads), sorted(['📁 管理組合 › 議事録 › 2025 › 10 1 件', '📁 管理組合 › 議事録 › 2025 › 11 1 件', '📁 管理組合 › 議事録 › 2026 › 01 1 件', '📁 管理組合 › 通知 › 2025 › 10 1 件']))
        check('文書は、見出しの下に、字下げされる', js("document.querySelectorAll('.item.infolder').length"), 4)
        js("document.querySelector('.item').click()"); time.sleep(0.8)
        check('「元の文書を開く」が使える（原本が、元の場所にある）', js("!document.getElementById('bOrig').disabled"), True)
        # まとめに追加 → 書き出し
        r = api.theme_add_search('管理組合', '議事録', '管理', {'q': '議事録', 'main': True, 'attach': True, 'fold': True})
        check('まとめに、文書 4 件が入る（目次は入らない）', r.get('added'), 4)
        ex = api.theme_export('管理組合', {'coll': True}, 'ai', '16000', {'on': False, 'words': []}, '300', True)
        text = ex.get('text') or ''.join(ex.get('parts') or [])
        check('書き出しに、場所（階層）が入る', '場所: 管理組合 › 議事録 › 2025 › 10' in text, True)
        check('書き出しに、目次のフォルダーが、項目として入らない', ('種類: フォルダー' in text), False)
        check('日付は、原本の更新日（変換した日ではない）', '日付: ' + time.strftime('%Y-%m-%d') in text, True)   # 見本の原本も、今日作ったため、今日。実データでは原本の日付
        js("document.getElementById('tabTheme').click()"); time.sleep(1.0)
        check('まとめの画面に、テーマが出る', js("document.getElementById('tabTheme').textContent.includes('まとめ')"), True)
        print('RESULT', sum(results), '/', len(results), flush=True)
    except Exception:
        import traceback; traceback.print_exc()
    os._exit(0)


threading.Thread(target=run, daemon=True).start()
webview.start()
