"""差し替えの反映を、実際の HandyConvert.exe を呼んで、通しで確かめる（画面なし）。
    ..\\HandyConvert\\.venv\\Scripts\\python tests\\e2e_refresh.py
設定は一時フォルダー。Convert の exe は、同じ並びの HandyConvert\\dist から探す。"""
import os, sys, tempfile, time
os.environ['APPDATA'] = tempfile.mkdtemp(prefix='hs_e2e_')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..')); sys.path.insert(0, os.path.join(HERE, '..', '..', 'HandyConvert')); sys.path.insert(0, os.path.join(HERE, '..', '..', 'HandyConvert', 'tests'))
import handy_search
import converter, convert_cli
from test_convert import make_pdf, _docx_bytes
from email.message import EmailMessage

work = tempfile.mkdtemp(prefix='hs_e2e_docs_')
from PIL import Image
png = os.path.join(work, 'x.png'); Image.new('RGB', (60, 60), 'gray').save(png)
scan = os.path.join(work, 'scan.pdf'); make_pdf(scan, [[]], image=png)
out = os.path.join(work, 'out'); os.makedirs(out)
for k, stem in enumerate(['同じ表題', '同じ表題 (1)']):
    m = EmailMessage(); m['Subject'] = '同じ表題'; m['From'] = 'a@example.com'; m['To'] = 'b@example.com'; m['Date'] = 'Mon, 02 Nov 2026 10:00:00 +0900'
    m.set_content('契約書を送ります。')
    m.add_attachment(open(scan, 'rb').read(), maintype='application', subtype='pdf', filename='契約書.pdf')
    src = os.path.join(work, 'm%d.eml' % k); open(src, 'wb').write(m.as_bytes())
    r = converter.convert(src, stem=stem, mail_attach_md=True, source_info=True)
    convert_cli.write_result(r, src, out, stem=stem)

api = handy_search.Api()
api.add_collection('t', [out])
api.idx.update('t')
print('索引（差し替え前）: "改訂版の本文" =', len(api.idx.search('改訂版の本文')), '件 / 検索できない書類 =', api.idx.stats()['unsearchable'])
time.sleep(2.5)
make_pdf(os.path.join(out, '同じ表題 (1)_attachments', '契約書.pdf'), [[(20, 780, '契約書'), (11, 740, '改訂版の本文です。')]])
print('差し替えの検出:', {k: v for k, v in api.find_changes('t').items() if k != 'changes'})
api._prefs = lambda: {'convert_path': os.path.abspath(os.path.join(HERE, '..', '..', 'HandyConvert', 'dist', 'HandyConvert.exe'))}
print(api.apply_changes('t'))
t = time.time()
while api.poll_update()['running'] and time.time() - t < 120: time.sleep(0.3)
u = api.poll_update(); print('反映:', u['stats'], u['error'])
r = api.idx.search('改訂版の本文')
print('索引（反映後）: "改訂版の本文" =', len(r), '件', [x['rel'] for x in r], '/ 検索できない書類 =', api.idx.stats()['unsearchable'])
print('差し替え後の再検出:', api.find_changes('t')['pairs'])
ok = len(r) == 1 and '同じ表題 (1)' in r[0]['rel'] and api.idx.stats()['unsearchable'] == 1 and u['stats']['refreshed'] == 1
print('RESULT', 'OK' if ok else 'NG')
sys.stdout.flush(); os._exit(0 if ok else 1)
