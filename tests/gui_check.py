"""Handy Index の画面を、実際のウィンドウで確かめる（OS のダイアログは出さない。設定は一時フォルダー）。

    ..\\HandyConvert\\.venv\\Scripts\\python tests\\gui_check.py
"""
import os, sys, tempfile, threading, time, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.environ['APPDATA'] = tempfile.mkdtemp(prefix='hs_appdata_')
import webview
import handy_search

root = tempfile.mkdtemp(prefix='hs_docs_')
def put(rel, text):
    p = os.path.join(root, *rel.split('/')); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'w', encoding='utf-8', newline='\n').write(text)
sys.path.insert(0, os.path.dirname(__file__))
from test_core import MAIL, PDFMD
put('理事会案内.md', MAIL); put('理事会案内_attachments/議案.pdf.md', PDFMD); put('理事会案内_attachments/議案.pdf', 'x')
put('メモ.md', '# 雑記\n\nゴミ出しのルールを決める。\n')
put('洗浄の案内.md', '# 洗浄の案内\n\n排水管の洗浄は来月の十日に実施する予定です\n')
for _v in (1, 2, 3): put('操作説明 v%d.md' % _v, '# 操作説明\n\n夜間照明は、設定の「照明」から、時刻を決めて自動で切り替えられます。\n')
for _i in range(3): put('洗浄の返信%d.md' % _i, '# Re 洗浄\n\n了解です。\n\n> 排水管の洗浄は来月の十日に実施する予定です\n')

api = handy_search.Api()
w = webview.create_window('t', html=handy_search.build_html(), js_api=api, width=1300, height=850, x=20, y=20)
api._window = w
results = []
def js(c): return w.evaluate_js(c)
def check(name, got, want):
    ok = got == want; results.append(ok)
    print(('OK ' if ok else 'NG ') + name + ('' if ok else f'\n    実際: {got!r}\n    期待: {want!r}'), flush=True)
def waitfor(cond, sec=10):
    t = time.time()
    while time.time() - t < sec:
        if js(cond): return True
        time.sleep(0.2)
    return False

def run():
    t0 = time.time()
    time.sleep(10)
    check('初回は、「対象・索引」タブが開く', waitfor("!document.getElementById('paneColl').hidden", 30), True)
    print('dialog after', round(time.time()-t0,1), flush=True)
    api.add_collection('管理組合', [root])
    js("renderColls()"); time.sleep(0.5)
    check('対象の一覧に出る', js("document.querySelectorAll('#collList .coll').length >= 1"), True)
    js("document.getElementById('cName').value = '別の対象'; document.getElementById('cRoot').value = %s; document.getElementById('cAdd').click()" % __import__('json').dumps(root))
    check('「登録して索引を作る」で、登録と同時に索引ができる', waitfor("document.querySelector('#collList').textContent.includes('10 件を索引済み')"), True)
    check('登録した対象が、検索の対象に選ばれる', js("document.getElementById('fColl').value"), '別の対象')
    check('左の一覧に、対象が並ぶ', js("document.querySelectorAll('#cList .crow').length"), 2)
    js("document.querySelector('#cList .crow[data-n=\"別の対象\"]').click()"); time.sleep(0.4)
    check('一覧の対象を選ぶと、右にその対象が出る', js("document.querySelector('#collList h3').textContent"), '別の対象')
    js("document.getElementById('cFilter').value = '管理'; document.getElementById('cFilter').dispatchEvent(new Event('input'))"); time.sleep(0.3)
    check('絞り込みで、一覧が減る', js("document.querySelectorAll('#cList .crow').length"), 1)
    js("document.getElementById('cFilter').value = ''; document.getElementById('cFilter').dispatchEvent(new Event('input'))"); time.sleep(0.3)
    js("window.confirm = () => true; document.querySelector('[data-act=del]').click()"); time.sleep(1.0)
    js("document.querySelector('#cList .crow[data-n=\"管理組合\"]').click()"); time.sleep(0.4)
    js("document.querySelector('[data-act=upd]').click()")
    check('索引ができる', waitfor("document.querySelector('#collList').textContent.includes('10 件を索引済み')"), True)
    js("document.getElementById('tabSearch').click(); document.getElementById('fThread').checked = false"); time.sleep(0.5)      # 同じ名前の系列の選定リストは、gui_check_folder.py で確かめる（ここでは、引用・版違いの確認のため、切る）
    js("document.getElementById('q').value='修繕積立金'; document.getElementById('btnGo').click()"); time.sleep(1.2)
    check('検索結果が出る（メールと PDF の 2 件）', js("document.querySelectorAll('.item').length"), 2)
    check('語に印が付く', js("document.querySelectorAll('.item .s mark').length > 0"), True)
    check('詳細に、本文と印が出る', js("document.querySelectorAll('#excerpt mark').length > 0"), True)
    # ↑↓ キーで、前後の文書を選ぶ（一覧をスクロールしない）
    js("document.getElementById('items').dispatchEvent(new Event('x')); document.body.focus()")
    key = "document.dispatchEvent(new KeyboardEvent('keydown', {key:'%s', bubbles:true, cancelable:true}))"
    sel = "[...document.querySelectorAll('.item')].findIndex(e => e.classList.contains('sel'))"
    check('最初の文書が選ばれている', js(sel), 0)
    js(key % 'ArrowDown'); time.sleep(0.8)
    check('↓ キーで、次の文書が選ばれる', js(sel), 1)
    js(key % 'ArrowDown'); time.sleep(0.3)
    check('末尾で ↓ を押しても、動かない', js(sel), 1)
    js(key % 'ArrowUp'); time.sleep(0.8)
    check('↑ キーで、前の文書に戻る', js(sel), 0)
    check('キーの既定の動作（スクロール）は止める', js("(() => { const ev = new KeyboardEvent('keydown', {key:'ArrowDown', bubbles:true, cancelable:true}); document.dispatchEvent(ev); return ev.defaultPrevented; })()"), True)
    time.sleep(0.8)
    js("document.getElementById('fKind').focus()")
    js("(() => { const ev = new KeyboardEvent('keydown', {key:'ArrowUp', bubbles:true, cancelable:true}); document.getElementById('fKind').dispatchEvent(ev); })()"); time.sleep(0.5)
    check('種類の選択欄の中では、↑↓ は奪わない（選択が動かない）', js(sel), 1)
    js("[...document.querySelectorAll('.item')].find(e => e.textContent.includes('メール')).click()"); time.sleep(0.8)
    check('変換の注意は、件数つきで、たたんで出る', js("(() => { const d = document.querySelector('#detail details.notes'); return !!d && !d.open && /変換の注意 \\d+ 件/.test(d.querySelector('summary').textContent); })()"), True)
    check('注意が出る（検索できない書類）', js("document.querySelector('#detail').textContent.includes('一部の文字を取れていません')"), True)
    js("document.getElementById('q').value='管'; document.getElementById('btnGo').click()"); time.sleep(0.8)
    check('日本語 1 文字は、案内が出る', js("document.getElementById('summary').textContent.includes('2 文字以上')"), True)
    js("document.getElementById('q').value='ゴミ'; document.getElementById('fKind').value='メール'; document.getElementById('btnGo').click()"); time.sleep(0.8)
    check('種類で絞ると 0 件', js("document.getElementById('summary').textContent.startsWith('0 件')"), True)
    js("document.getElementById('fKind').value=''; document.getElementById('q').value=''; document.getElementById('fUns').checked=true; document.getElementById('btnGo').click()"); time.sleep(0.8)
    check('「検索できない書類」だけの一覧', js("document.querySelectorAll('.item').length"), 1)
    # 大文字小文字を区別（正規表現のときだけ使える）
    check('正規表現でないときは、「区別」を選べない', js("document.getElementById('fCase').disabled"), True)
    js("document.getElementById('fRe').checked=true; document.getElementById('fRe').dispatchEvent(new Event('change'))"); time.sleep(0.3)
    check('正規表現にすると、「区別」を選べる', js("document.getElementById('fCase').disabled"), False)
    js("document.getElementById('fUns').checked=false; document.getElementById('q').value='ＰＤＦ|pdf'; document.getElementById('btnGo').click()"); time.sleep(0.8)
    n_ci = js("document.querySelectorAll('.item').length")
    js("document.getElementById('q').value='PDF'; document.getElementById('fCase').checked=true; document.getElementById('fCase').dispatchEvent(new Event('change'))"); time.sleep(1.0)
    n_cs = js("document.querySelectorAll('.item').length")
    js("document.getElementById('q').value='pdf'; document.getElementById('btnGo').click()"); time.sleep(0.8)
    n_cs_lower = js("document.querySelectorAll('.item').length")
    js("document.getElementById('fCase').checked=false; document.getElementById('fCase').dispatchEvent(new Event('change'))"); time.sleep(1.0)
    n_ci_lower = js("document.querySelectorAll('.item').length")
    check('区別しないほうが、区別するより、同じか多く当たる', n_ci_lower >= n_cs_lower, True)
    js("document.getElementById('fRe').checked=false; document.getElementById('fRe').dispatchEvent(new Event('change')); document.getElementById('fCase').checked=false"); time.sleep(0.3)
    js("document.getElementById('q').value=''; document.getElementById('fUns').checked=true; document.getElementById('btnGo').click()"); time.sleep(0.8)
    js("document.getElementById('fUns').checked=false; document.getElementById('q').value='排水管の洗浄'; document.getElementById('btnGo').click()"); time.sleep(0.8)
    check('引用の重複は、元の 1 件にまとまる', js("document.querySelectorAll('.item').length"), 1)
    check('「ほか 3 通に引用」と出る', js("document.querySelector('.foldbtn') && document.querySelector('.foldbtn').textContent.includes('ほか 3 通に引用')"), True)
    js("document.querySelector('.foldbtn').click()"); time.sleep(0.3)
    check('クリックで、引用のメールの一覧が開く', js("document.querySelectorAll('.foldlist .sub').length"), 3)
    js("document.querySelector('.foldlist .sub').click()"); time.sleep(0.8)
    check('引用のメールを選ぶと、詳細が出る', js("document.querySelector('#detail h2').textContent.includes('Re 洗浄')"), True)
    js("document.getElementById('fFold').checked=false; document.getElementById('fFold').dispatchEvent(new Event('change'))"); time.sleep(0.8)
    check('「まとめる」を外すと、4 件が並ぶ（切り替えで、自動で検索し直す）', js("document.querySelectorAll('.item').length"), 4)
    js("document.getElementById('fFold').checked=true; document.getElementById('fFold').dispatchEvent(new Event('change'))"); time.sleep(0.8)
    check('入れ直すと、また 1 件', js("document.querySelectorAll('.item').length"), 1)
    # ---- 選定リスト ----
    js("document.getElementById('fUns').checked=false; document.getElementById('q').value='理事会'; document.getElementById('btnGo').click()"); time.sleep(0.8)
    js("[...document.querySelectorAll('.item')].find(e => e.textContent.includes('メール')).click()"); time.sleep(0.8)
    js("document.getElementById('bTheme').click()"); time.sleep(0.6)
    check('「選定リストに入れる」の画面が開く', js("document.getElementById('dlgAdd').open"), True)
    js("document.getElementById('addName').value='理事会の案内'; document.getElementById('addCat').value='管理'; document.getElementById('addGo').click()"); time.sleep(0.6)
    check('追加できる', js("document.getElementById('addMsg').textContent.includes('に足しました')"), True)
    js("document.getElementById('addGo').click()"); time.sleep(0.5)
    check('同じ場所は、2 度目は、もう入っていると言う', js("document.getElementById('addMsg').textContent.includes('もう入っています')"), True)
    js("document.getElementById('addClose').click()"); time.sleep(0.3)
    js("document.getElementById('tabTheme').click()"); time.sleep(1.0)
    check('選定リストは、別のタブ（検索の画面は隠れる）', js("document.getElementById('paneSearch').hidden && !document.getElementById('paneTheme').hidden"), True)
    check('左に、カテゴリーとテーマが出る', js("document.getElementById('thTree').textContent.includes('管理') && document.getElementById('thTree').textContent.includes('理事会の案内')"), True)
    js("document.querySelector('.throw').click()"); time.sleep(0.8)
    check('テーマを選ぶと、中央に抜粋の一覧が出る', js("document.querySelectorAll('#thClips .clip').length"), 1)
    js("document.querySelector('#thClips .clip').click()"); time.sleep(1.0)
    check('抜粋を押すと、内容が出る', js("document.getElementById('thPrev').textContent.includes('Viewer で開く')"), True)
    check('テーマだけを作る欄は無い', js("!document.getElementById('thNewName')"), True)
    js("[...document.querySelectorAll('.throw')].find(e => e.textContent.includes('理事会の案内')).click()"); time.sleep(0.6)
    js("document.querySelector('.cpick').click()"); time.sleep(0.2)
    js("window.__p = ['別のテーマ', '管理']; window.prompt = () => window.__p.shift(); document.getElementById('thTo').value = 'new'; document.getElementById('thCopy').click()"); time.sleep(1.2)
    check('別のテーマへコピーできる', js("[...document.querySelectorAll('.throw')].some(e => e.textContent.includes('別のテーマ') && e.textContent.includes('1'))"), True)
    js("document.getElementById('exText').value = ''; document.querySelector('.catExp').click()"); time.sleep(1.2)
    check('カテゴリーの見出しから、そのカテゴリーの文書目録を書き出せる', js("document.getElementById('exScope').value.startsWith('c:') && document.getElementById('exText').value.startsWith('# 文書目録')"), True)
    js("document.getElementById('exMask').checked=true; document.getElementById('exMask').dispatchEvent(new Event('change')); document.getElementById('exWords').value='鈴木=Bさん'; document.getElementById('exGo').click()"); time.sleep(1.0)
    check('書き出しの結果が出る', js("document.getElementById('exText').value.includes('第6回理事会のご案内')"), True)
    check('メールアドレスが伏せられる', js("!document.getElementById('exText').value.includes('yamada@example.com')"), True)
    check('伏せた件数が出る', js("document.getElementById('exReport').textContent.includes('メールアドレス')"), True)
    js("document.getElementById('exMask').checked=false; document.getElementById('exMask').dispatchEvent(new Event('change')); document.getElementById('exFmt').value='draft'; document.getElementById('exGo').click()"); time.sleep(1.0)
    check('原稿用は、引用と出典になる', js("document.getElementById('exText').value.includes('> ') && document.getElementById('exText').value.includes('出典:')"), True)
    js("document.getElementById('tabSearch').click()"); time.sleep(0.3)
    # 一括で選定リストに入れる（すべて表示 → 1 件外す → 追加）
    js("document.getElementById('btnAll').click()"); time.sleep(1.0)
    n_all = js("document.querySelectorAll('.pick').length")
    check('検索結果に、まとめる選びの欄が出る（初めは、全部が入っている）', js("!document.getElementById('bulk').hidden && [...document.querySelectorAll('.pick')].every(c => c.checked)"), True)
    js("document.querySelector('.pick').click()"); time.sleep(0.3)
    check('1 件外すと、件数が 1 減る', js("document.getElementById('bkCount').textContent.startsWith('%d 件')" % (n_all - 1)), True)
    js("document.getElementById('bkAdd').click()"); time.sleep(0.6)
    check('一括の追加画面が開く', js("document.getElementById('dlgAdd').open && document.getElementById('addWhat').textContent.includes('いまの検索の結果すべて')"), True)
    js("document.getElementById('addName').value='一括のテーマ'; document.getElementById('addGo').click()"); time.sleep(1.0)
    check('外したものを除いて、まとめて足せる', js("document.getElementById('addMsg').textContent.includes('%d か所を足しました')" % (n_all - 1)), True)
    js("document.getElementById('addClose').click()"); time.sleep(0.3)
    js("document.getElementById('tabTheme').click()"); time.sleep(1.0)
    check('選定リストの画面に、一括のテーマが出る', js("document.getElementById('thTree').textContent.replace(/\\s+/g, ' ').includes('一括のテーマ %d')" % (n_all - 1)), True)
    js("document.getElementById('exFmt').value='ai'; document.getElementById('exFmt').dispatchEvent(new Event('change')); document.getElementById('exScope').value=[...document.getElementById('exScope').options].find(o => o.textContent.includes('一括のテーマ')).value; document.getElementById('exSize').value='4000'; document.getElementById('exClip').value='300'; document.getElementById('exGo').click()"); time.sleep(1.2)
    check('AI 用の書き出しに、一括の件が入る', js("document.getElementById('exText').value.length > 100"), True)
    js("document.getElementById('tabSearch').click()"); time.sleep(0.3)
    js("document.getElementById('btnAbout').click()"); time.sleep(1.0)
    check('「このアプリについて」に、版とビルド日が出る', js("/v\\d+\\.\\d+\\.\\d+.*ビルド: (\\d{4}-\\d\\d-\\d\\d \\d\\d:\\d\\d|開発中)/.test(document.querySelector('#dlgAbout h3').textContent)"), True)
    check('「このアプリについて」に、ほかのアプリの場所が 3 つ出る', js("document.querySelectorAll('#appList .row').length"), 3)
    check('入力欄に、自動で見つかった場所か、見つからない案内が出る', js("[...document.querySelectorAll('#appList input')].every(i => i.placeholder.length > 0)"), True)
    js("document.getElementById('aClose').click()"); time.sleep(0.3)
    # 開く（実際には起動しない: 引数の組み立てだけ確かめる）
    launched = []
    import subprocess
    orig, orig_sf = subprocess.Popen, os.startfile
    subprocess.Popen = lambda *a, **k: launched.append(a[0]) or None
    os.startfile = lambda p, *a: launched.append(['startfile', p])        # 利用者の画面でアプリを起動しない
    try:
        r = api.open_viewer(api.idx.search('駐車場')[0]['doc_id'], 17, '駐車場')
    finally:
        subprocess.Popen, os.startfile = orig, orig_sf
    check('Viewer の起動引数に --line と --find が付く（見つからなければ関連づけ）', (r.get('via') == '関連づけ' and launched[0][0] == 'startfile') or ('--line' in launched[0] and '--find' in launched[0]), True)
    # 版違いの重複: 同じ記述の 3 版が、1 件にまとまり、「ほか 2 版」が出る
    for _v, _t in ((1, 1700000000), (2, 1700086400), (3, 1700172800)): os.utime(os.path.join(root, '操作説明 v%d.md' % _v), (_t, _t))
    api.idx.update('管理組合')
    js("document.getElementById('q').value='夜間照明'; document.getElementById('btnGo').click()"); time.sleep(1.2)
    check('版違いの同じ記述は、1 件にまとまる（最新の版が代表）', js("[...document.querySelectorAll('.item')].map(e => e.textContent.includes('操作説明 v3') || e.querySelector('.m')?.textContent.includes('v3.md'))"), [True])
    check('「ほか 2 版に同じ記述」が出る', js("document.querySelector('.foldbtn')?.textContent.includes('ほか 2 版に同じ記述')"), True)
    js("document.querySelector('.foldbtn').click()"); time.sleep(0.3)
    check('開くと、古い版が新しい順に並ぶ', js("[...document.querySelectorAll('.foldlist .sub')].map(e => /v(\\d)/.exec(e.textContent)[1]).join('')"), '21')
    check('概要に、版違いの件数が出る', js("document.getElementById('summary').textContent.includes('版違いの同じ記述 2 件')"), True)
    js("document.getElementById('fFold').click()"); time.sleep(1.2)
    check('チェックを外すと、3 件とも並ぶ', js("document.querySelectorAll('.item').length"), 3)
    js("document.getElementById('fFold').click()"); time.sleep(0.8)
    print('RESULT', sum(results), '/', len(results), flush=True)
    os._exit(0)

threading.Thread(target=lambda: (lambda: None)() or run(), daemon=True).start()
webview.start()
