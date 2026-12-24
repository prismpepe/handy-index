// 説明書・README 用の画面写真を撮る（架空の見本の文書を使う）。
//   node tools/make_screenshots.mjs   → docs/images/HandyIndex-*.png
// 一時の設定フォルダーで動かすので、利用者のデータ（%APPDATA%）には触れない。終わったら、起動したアプリと見本を消す。
import { spawn, execSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';

const root = 'F:/@develop_by_AI/Claude/HandySearch';
const py = 'F:/@develop_by_AI/Claude/HandyConvert/.venv/Scripts/python.exe';
const PORT = 9376;
const tmp = mkdtempSync(join(tmpdir(), 'hishot_'));
const base = 'F:/Handy Index 見本';                       // 画面に写るので、利用者名の入らない場所にする
if (existsSync(base)) throw new Error(base + ' が、すでにあります');
const docs = join(base, '管理組合');

const put = (rel, container, title, body) => {
  const p = join(docs, rel); mkdirSync(dirname(p), { recursive: true });
  const src = rel.split('/').pop().replace(/\.md$/, '');
  writeFileSync(p, `<!-- Handy Convert 出典\nsource: ${src}\ncontainer: ${container}\nvia: フォルダー\ntype: PDF\n-->\n\n# ${title}\n\n${body}\n`);
};
for (const [n, m] of [[1, 4], [2, 5], [3, 6]]) {
  put(`理事会議事録/第${n}回理事会議事録.pdf.md`, '理事会議事録', `第${n}回 理事会議事録`,
    `2026年${m}月の理事会の記録です。\n\n## 議題1 排水管の更新\n\n排水管の更新は、第${n}回の調査の結果を見て進めます。見積もりを2社から取ります。\n\n## 議題2 駐輪場\n\n駐輪場の番号を付け直します。`);
}
put('点検/排水管調査報告書.pdf.md', '点検', '排水管調査報告書', '## 調査の結果\n\n排水管の内側にさびが見られました。5年以内の更新をすすめます。\n\n## 費用の目安\n\n約1,200万円です。修繕積立金から支払います。');
put('お知らせ/断水のお知らせ.pdf.md', 'お知らせ', '断水のお知らせ', '排水管の清掃のため、9月6日の10時から12時まで水が使えません。');
put('お知らせ/夏祭りのご案内.pdf.md', 'お知らせ', '夏祭りのご案内', '中庭で夏祭りを開きます。どなたでも参加できます。');
for (const m of ['07', '08', '09']) put(`月次報告/月次報告書 2026年${m}月.pdf.md`, '月次報告', `月次報告書 2026年${m}月`, `管理費と修繕積立金の残高を報告します。${Number(m)}月の支出は予定どおりです。`);

const out = join(root, 'docs', 'images'); mkdirSync(out, { recursive: true });
const env = { ...process.env, APPDATA: tmp, PYTHONIOENCODING: 'utf-8', WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${PORT}` };
const proc = spawn(py, ['handy_search.py'], { cwd: root, env, stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const stop = () => { try { execSync(`taskkill /PID ${proc.pid} /T /F`, { stdio: 'ignore' }); } catch { } };
try {
  let page = null;
  for (let i = 0; i < 60 && !page; i++) { await sleep(500); try { page = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(p => p.type === 'page'); } catch { } }
  if (!page) throw new Error('アプリに接続できません');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise(r => ws.addEventListener('open', r));
  let id = 0; const wait = new Map();
  ws.addEventListener('message', e => { const m = JSON.parse(e.data); if (m.id && wait.has(m.id)) { wait.get(m.id)(m); wait.delete(m.id); } });
  const send = (method, params = {}) => new Promise(r => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const ev = async expr => (await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true })).result.result.value;
  const click = async idn => { await ev(`document.getElementById('${idn}').click()`); await sleep(900); };
  const shot = async name => { const r = await send('Page.captureScreenshot', { format: 'png' }); writeFileSync(join(out, `HandyIndex-${name}.png`), Buffer.from(r.result.data, 'base64')); console.log('撮影:', name); };
  await send('Emulation.setDeviceMetricsOverride', { width: 1200, height: 760, deviceScaleFactor: 1, mobile: false });
  for (let i = 0; i < 80; i++) { if (await ev(`!!(window.pywebview && window.pywebview.api && window.pywebview.api.get_state)`)) break; await sleep(250); }
  await sleep(1200);
  await click('tabColl');
  await ev(`document.getElementById('cName').value = '管理組合'; document.getElementById('cRoot').value = ${JSON.stringify(docs.replace(/\//g, '\\'))}`);
  await shot('register');
  await click('cAdd'); await sleep(3000);
  await click('tabSearch');
  await ev(`document.getElementById('q').value = '排水管'`); await click('btnGo'); await sleep(800);
  await shot('search');
  await click('bkAdd');
  await ev(`document.getElementById('addName').value = '排水管'; document.getElementById('addName').dispatchEvent(new Event('input')); document.getElementById('addCat').value = '修繕'`);
  await click('addGo'); await click('addClose');
  await ev(`document.getElementById('q').value = ''; document.getElementById('fTree').checked = true; document.getElementById('fTree').dispatchEvent(new Event('change'))`);
  await click('btnAll'); await shot('tree');
  await ev(`document.getElementById('fTree').checked = false`);
  await click('tabTheme'); await ev(`document.querySelector('.throw').click()`); await sleep(900);
  await click('exGo'); await shot('list');
} finally { stop(); await sleep(1000); rmSync(base, { recursive: true, force: true }); }
