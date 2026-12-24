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
                 ('議事録/2026/01/臨時総会議事録.txt', '臨時総会の議事録です。'), ('通知/2025/10/お知らせ.txt', '理事会の議事録を掲示します。')] + [('明細/2025/%s/入出金明細書 2025年%s月.txt' % (m, m), '入出金の確認。残高は %s 月のとおり。' % m) for m in ('10', '11', '12')]:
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
        check('索引ができる（階層ごとの目次 15 + 文書 7 = 22 件）', waitfor("document.querySelector('#collList').textContent.includes('22 件を検索できます')", 30), True)
        js("document.getElementById('tabSearch').click(); document.getElementById('fThread').checked = false"); time.sleep(0.5)
        js("document.getElementById('q').value='議事録'; document.getElementById('btnGo').click()"); time.sleep(1.5)
        check('結果は、文書だけ（目次は並ばない）', js("[...document.querySelectorAll('.item .badge:first-child')].map(e => e.textContent).filter(t => t === 'フォルダー').length"), 0)
        check('ふつうは、平らに並ぶ（木にならない）', js("document.querySelectorAll('.fnode').length"), 0)
        check('「場所」の絞り込みが出る', js("!document.getElementById('placeBox').hidden && [...document.querySelectorAll('#fPlace option')].some(o => o.textContent === '管理組合 › 明細')"), True)
        check('文書が 4 件', js("document.querySelectorAll('.item').length"), 4)
        check('記号・空白の違いを無視するチェックがあり、既定でオン', js("document.getElementById('fLoose').checked"), True)
        js("document.getElementById('fThread').checked = true; document.getElementById('q').value='残高'; document.getElementById('btnGo').click()"); time.sleep(1.5)
        check('月違いの明細書が、系列として、1 件にまとまる', js("document.querySelectorAll('.item').length"), 1)
        check('代表は、いちばん新しい月', js("document.querySelector('.item .t').textContent.includes('12月')"), True)
        check('「同じ名前の系列、ほか 2 件」が出る', js("document.querySelector('.item .foldbtn').textContent.includes('同じ名前の系列、ほか 2 件')"), True)
        js("document.querySelector('.item .foldbtn').click()"); time.sleep(.3)
        check('開くと、ほかの月（場所つき）が出る', js("[...document.querySelectorAll('.item .sub')].map(e => e.textContent).filter(t => t.includes('管理組合 › 明細 › 2025 ›')).length"), 2)
        js("document.getElementById('fPlace').value = '管理組合 › 議事録'; document.getElementById('fPlace').dispatchEvent(new Event('change'))"); time.sleep(1.2)
        check('場所で絞ると、その下だけ（残高は、議事録の下に無い）', js("document.querySelectorAll('.item').length"), 0)
        js("document.getElementById('fThread').checked = false; document.getElementById('fPlace').value = ''; document.getElementById('fPlace').dispatchEvent(new Event('change')); document.getElementById('q').value='議事録'; document.getElementById('btnGo').click()"); time.sleep(1.5)
        js("document.getElementById('fTree').click()"); time.sleep(1.5)
        paths = js("[...document.querySelectorAll('.fnode')].map(e => e.dataset.path)")
        check('フォルダーの階層が、木になる（親の下に、子）', sorted(paths), sorted(['管理組合', '管理組合 › 議事録', '管理組合 › 議事録 › 2025', '管理組合 › 議事録 › 2025 › 10', '管理組合 › 議事録 › 2025 › 11',
                                                              '管理組合 › 議事録 › 2026', '管理組合 › 議事録 › 2026 › 01', '管理組合 › 通知', '管理組合 › 通知 › 2025', '管理組合 › 通知 › 2025 › 10']))
        check('子のフォルダーは、親の body の中にある', js("document.querySelectorAll('.fnode[data-path=\"管理組合 › 議事録\"] > .fbody > .fnode').length"), 2)
        check('見出しに、その下の文書の件数が出る', js("[...document.querySelectorAll('.fnode')].filter(e => e.dataset.path === '管理組合' || e.dataset.path === '管理組合 › 議事録').map(e => e.querySelector(':scope > .fhead .muted').textContent.trim())"), ['4 件', '3 件'])
        # たたむ・開く
        sel = ".fnode[data-path=\"管理組合 › 議事録\"]"
        js("document.querySelector('%s > .fhead').click()" % sel); time.sleep(.3)
        check('見出しをクリックすると、たためる（中の文書が、隠れる）', js("document.querySelectorAll('.item').length - [...document.querySelectorAll('.item')].filter(e => e.offsetParent !== null).length"), 3)
        check('たたんだ見出しは、▸ になる', js("document.querySelector('%s > .fhead .car').textContent" % sel), '▸')
        js("document.getElementById('btnGo').click()"); time.sleep(1.5)
        check('検索し直しても、たたんだ状態が保たれる', js("document.querySelector('%s').classList.contains('collapsed')" % sel), True)
        js("document.getElementById('bkUnfold').click()"); time.sleep(.3)
        check('「階層を開く」で、すべて開く', js("[...document.querySelectorAll('.item')].filter(e => e.offsetParent !== null).length"), 4)
        js("document.getElementById('bkFold').click()"); time.sleep(.3)
        check('「階層をたたむ」で、すべてたたむ（最上位だけが見える）', js("[...document.querySelectorAll('.item')].filter(e => e.offsetParent !== null).length"), 0)
        js("document.getElementById('bkUnfold').click()"); time.sleep(.3)
        # キー移動は、たたまれた文書を飛ばす
        js("document.querySelector('.fnode[data-path=\"管理組合 › 議事録 › 2025\"] > .fhead').click()"); time.sleep(.2)
        js("document.querySelector('.item').click()"); time.sleep(.6)
        first = js("selIdx")
        js("document.dispatchEvent(new KeyboardEvent('keydown', {key:'ArrowDown', bubbles:true, cancelable:true}))"); time.sleep(.6)
        check('↓ キーは、たたまれた階層の文書を、飛ばす', js("document.querySelector('.item.sel').offsetParent !== null"), True)
        js("document.getElementById('bkUnfold').click()"); time.sleep(.2)
        # フォルダーのチェック: 中の文書を、まとめて外す
        js("document.querySelector('.fnode[data-path=\"管理組合 › 通知\"] > .fhead .fpick').click()"); time.sleep(.3)
        check('フォルダーのチェックを外すと、中の文書が、まとめて外れる', js("document.getElementById('bkCount').textContent.includes('外した 1 件')"), True)
        check('一部だけ外れた親は、「どちらでもない」', js("document.querySelector('.fnode[data-path=\"管理組合\"] > .fhead .fpick').indeterminate"), True)
        js("document.querySelector('.fnode[data-path=\"管理組合 › 通知\"] > .fhead .fpick').click()"); time.sleep(.3)
        js("document.querySelector('.item').click()"); time.sleep(0.8)
        check('「元の文書を開く」が使える（原本が、元の場所にある）', js("!document.getElementById('bOrig').disabled"), True)
        # テーマに入れる → 書き出し
        r = api.theme_add_search('管理組合', '議事録', '管理', {'q': '議事録', 'main': True, 'attach': True, 'fold': True})
        check('テーマに、文書 4 件が入る（目次は入らない）', r.get('added'), 4)
        ex = api.theme_export('管理組合', {'coll': True}, 'ai', '16000', {'on': False, 'words': []}, '300', True)
        text = ex.get('text') or ''.join(ex.get('parts') or [])
        check('書き出しに、場所（階層）が入る', '場所: 管理組合 › 議事録 › 2025 › 10' in text, True)
        check('書き出しに、目次のフォルダーが、項目として入らない', ('種類: フォルダー' in text), False)
        check('日付は、原本の更新日（変換した日ではない）', '日付: ' + time.strftime('%Y-%m-%d') in text, True)   # 見本の原本も、今日作ったため、今日。実データでは原本の日付
        js("document.getElementById('tabTheme').click()"); time.sleep(1.0)
        check('テーマの画面に、テーマが出る', js("document.getElementById('tabTheme').textContent.includes('テーマ')"), True)
        js("document.querySelector('.throw').click()"); time.sleep(0.8)
        js("document.getElementById('thSort').value = 'name'; document.getElementById('thSort').dispatchEvent(new Event('change'))"); time.sleep(0.5)
        rels = js("[...document.querySelectorAll('#thClips .clip')].map(e => e.textContent)")
        check('文書名順で、第1回が、第2回より前に出る', len(rels) == 4 and next(i for i, t in enumerate(rels) if '第1回' in t) < next(i for i, t in enumerate(rels) if '第2回' in t), True)
        # 同じ文書の別の箇所は、1 行にまとまる
        api.th.add_clip('管理組合', '二か所', '', '第1回理事会議事録.txt.md', 1, '')
        api.th.add_clip('管理組合', '二か所', '', '第1回理事会議事録.txt.md', 2, 'x')
        js("renderThemes()"); time.sleep(0.8)
        js("[...document.querySelectorAll('.throw')].find(e => e.textContent.includes('二か所')).click()"); time.sleep(0.8)
        check('同じ文書は 1 行で、件数は文書の数', js("[document.querySelectorAll('#thClips .clip').length, document.querySelectorAll('#thClips .place').length, document.getElementById('thCnt').textContent]"), [1, 2, '1 件'])
        js("document.querySelector('#thClips .cdoc').click()"); time.sleep(0.3)
        check('行のチェックで、文書の箇所がすべて選ばれる', js("document.getElementById('thMsg').textContent"), '2 か所を選んでいます')
        js("document.querySelector('#thClips .place .cpick').click()"); time.sleep(0.3)
        check('箇所のチェックを外すと、行は「一部」になる', js("[document.querySelector('#thClips .cdoc').indeterminate, document.getElementById('thMsg').textContent]"), [True, '1 か所を選んでいます'])
        api.th.delete_theme(api.idx.db.execute("SELECT id FROM themes WHERE name='二か所'").fetchone()[0]); js("renderThemes()"); time.sleep(0.6)
        # テーマを全部消す
        api.th.add_clip('管理組合', '全部消す', '', '第1回理事会議事録.txt.md', 1, '第1回')
        js("renderThemes()"); time.sleep(0.6)
        js("window.confirm = () => true; document.getElementById('thMore').click(); document.querySelector('#ctx button').click()"); time.sleep(1.0)
        check('「すべてのテーマを消す」で、この対象のテーマが無くなる（索引は残る）', (api.th.summary('管理組合')['themes'], api.idx.stats('管理組合')['docs'] > 0), (0, True))
        api.th.add_clip('管理組合', '再び', '', '第1回理事会議事録.txt.md', 1, '第1回')
        def settle():
            t = time.time()
            time.sleep(0.6)
            while api.poll_update()['running'] and time.time() - t < 60: time.sleep(0.3)
            time.sleep(1.2)

        def open_settings():
            js("document.getElementById('tabSearch').click()"); time.sleep(0.3)
            js("document.getElementById('tabColl').click()"); time.sleep(1.5)
        # 索引を作り直す（テーマは残る。チェックしたときだけ消える）
        open_settings()
        js("document.querySelector('[data-act=reset]').click()"); time.sleep(1.0)
        check('作り直しの確認画面が出て、「テーマもすべて消す」は外れている', js("document.getElementById('dlgRebuild').open && !document.getElementById('rbThemes').checked"), True)
        js("document.getElementById('rbGo').click()"); settle()
        check('テーマを残して作り直せる', (api.idx.stats('管理組合')['docs'], api.th.summary('管理組合')['themes']), (22, 1))
        js("document.querySelector('[data-act=reset]').click()"); time.sleep(1.0)
        js("document.getElementById('rbThemes').checked = true; document.getElementById('rbGo').click()"); settle()
        check('チェックすると、テーマも消える', (api.idx.stats('管理組合')['docs'], api.th.summary('管理組合')['themes']), (22, 0))
        # フォルダーの変化がテーマに影響するときは、更新の前に知らせる
        target = next(p for p in out.rglob('*.md') if p.name.startswith('第1回理事会議事録'))
        rel = os.path.relpath(target, out).replace('\\', '/')
        api.th.add_clip('管理組合', '影響', '', rel, 1, api.idx.db.execute("SELECT s.heading FROM sec s JOIN docs d ON d.id=s.doc_id WHERE d.rel=? ORDER BY s.ord", (rel,)).fetchone()[0])
        keep = target.read_bytes(); target.unlink()
        open_settings()
        check('削除の影響が、更新の前に出る', waitfor("(document.getElementById('impact') || {}).textContent?.includes('元の場所がなくなる項目 1 件')"), True)
        check('「設定」のタブと一覧に印が付く', js("document.getElementById('tabColl').textContent.includes('●') && document.querySelector('.crow b').textContent.startsWith('⚠')"), True)
        check('更新するまで、索引は前のまま', api.idx.stats('管理組合')['docs'], 22)
        check('このとき「今すぐ更新」は出ない', js("!document.querySelector('[data-act=upd]')"), True)
        js("document.querySelector('[data-act=accept]').click()"); settle()
        check('更新すると、索引が変わり、項目は残って「元の文書なし」', (api.idx.stats('管理組合')['docs'], [c['missing'] for c in api.th.themes('管理組合')[0]['clips']]), (21, [True]))
        check('知らせと印が消える', js("!document.getElementById('impact') && !document.getElementById('tabColl').textContent.includes('●')"), True)
        js("document.getElementById('tabTheme').click()"); time.sleep(1.0)
        js("document.querySelector('.throw').click()"); time.sleep(0.8)
        check('テーマの画面では、薄く表示するだけ（対応のボタンは無い）', js("document.querySelectorAll('.clip.gone').length === 1 && !document.getElementById('thRelink') && !document.getElementById('thMissing')"), True)
        target.write_bytes(keep)
        # フォルダーが見つからないとき
        gone = work / 'out_moved'
        out.rename(gone)
        open_settings()
        check('「フォルダーが見つかりません」と出て、更新と作り直しは使えない', js("!!document.getElementById('gone') && !document.querySelector('[data-act=upd]') && !document.querySelector('[data-act=reset]') && !!document.querySelector('[data-act=del]') && !!document.querySelector('[data-act=move]')"), True)
        check('索引は残る', api.idx.stats('管理組合')['docs'], 21)
        api.pick_folder = lambda: {'path': str(gone)}             # フォルダーを選ぶ画面は、出さない
        js("document.querySelector('[data-act=move]').click()"); settle()
        check('場所を指定し直すと、元に戻る', (js("!!document.getElementById('gone')"), api.idx.collections()['管理組合'] == [str(gone)]), (False, True))
        # 対象から外すとき、テーマも消すかを聞く（OK なら消える）
        api.th.add_clip('管理組合', '外す前', '', '第1回理事会議事録.txt.md', 1, '第1回')
        before = api.th.summary('管理組合')['themes']
        js("window.confirm = () => true; document.querySelector('#tabColl').click()"); time.sleep(0.8)
        js("document.querySelector('[data-act=del]').click()"); time.sleep(1.2)
        check('対象を外し、テーマも消すと、テーマが無くなる', (before > 0, api.th.summary('管理組合')['themes']), (True, 0))
        # 画面の操作のとおりに入れた項目は、何も変えていなければ、影響にならない
        api.add_collection('操作', [str(gone)]); api.update_index('操作'); settle()
        for word in ('', '議事録'):                              # 「すべて表示」と、言葉を入れた検索
            js("renderColls()"); js("document.getElementById('tabSearch').click()"); time.sleep(0.5)
            js("document.getElementById('fColl').value = '操作'; document.getElementById('fColl').dispatchEvent(new Event('change'))"); time.sleep(1.0)
            js("document.getElementById('q').value = '%s'; document.getElementById('%s').click()" % (word, 'btnGo' if word else 'btnAll')); time.sleep(1.5)
            js("document.getElementById('bkAdd').click()"); time.sleep(0.8)
            js("document.getElementById('addName').value = '操作%s'; document.getElementById('addGo').click()" % word); time.sleep(1.2)
            js("document.getElementById('addClose').click()")
        check('画面の操作で、テーマに入る', api.th.summary('操作')['themes'], 2)
        open_settings()
        js("[...document.querySelectorAll('.crow')].find(e => e.textContent.includes('操作')).click()"); time.sleep(2.0)
        check('何も変えていなければ、影響の知らせは出ない', js("!document.getElementById('impact') && !![...document.querySelectorAll('[data-act=upd]')].length"), True)
        api.remove_collection('操作')                          # 次の確認のために、片づける
        # 差し替えた添付があるときは、「設定」を開くだけで知らせる（ボタンは無い）
        md = work / 'mail'; (md / 'm_attachments').mkdir(parents=True)
        (md / 'm.md').write_text('# 件名\n\n| 添付ファイル | 大きさ | 変換結果 | 状態 |\n| --- | --- | --- | --- |\n| [a.pdf](m_attachments/a.pdf) | 1 KB |  | 変換の対象外 |\n', encoding='utf-8')
        (md / 'm_attachments' / 'a.pdf').write_bytes(b'%PDF-1.4')
        os.utime(md / 'm_attachments' / 'a.pdf', (time.time() + 60, time.time() + 60))
        api.add_collection('メール', [str(md)])
        js("document.getElementById('tabSearch').click()"); time.sleep(0.5)
        js("document.getElementById('tabColl').click()")
        check('差し替えた添付の件数と「変換して反映」が出る', waitfor("(document.getElementById('chgBox') || {}).textContent?.includes('差し替えた添付が 1 件') && !!document.querySelector('[data-act=apply]')"), True)
        print('RESULT', sum(results), '/', len(results), flush=True)
    except Exception:
        import traceback; traceback.print_exc()
    os._exit(0)


threading.Thread(target=run, daemon=True).start()
webview.start()
