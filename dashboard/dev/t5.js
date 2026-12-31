// 每日會議頁的瀏覽器測試（Playwright）。
// 用法：python3 dashboard/dev/make_test.py && (cd dashboard && python3 -m http.server 8765 &)
//       NODE_PATH=$(npm root -g) SHOT_DIR=/某個資料夾 node dashboard/dev/t5.js
// 資料：dev/meeting_fixture.json（假資料）靠 Playwright 攔截 data/meeting.json 這個請求餵給頁面，不碰 dashboard/data/。
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
const BASE = process.env.MT_BASE || 'http://localhost:8765/test.html';
const SHOT = process.env.SHOT_DIR || '.';
const FIX = JSON.parse(fs.readFileSync(path.join(__dirname, 'meeting_fixture.json'), 'utf8'));
const fails = [], errs = [];
const eq = (a, b, m) => { if (JSON.stringify(a) !== JSON.stringify(b)) fails.push(`${m}: got ${JSON.stringify(a)} want ${JSON.stringify(b)}`); };
const ok = (c, m) => { if (!c) fails.push(m); };
const WD = ['日', '一', '二', '三', '四', '五', '六'];
const dl = d => `${+d.slice(5, 7)}/${+d.slice(8, 10)}（${WD[new Date(d + 'T12:00:00').getDay()]}）`;

async function mk(browser, tag, opts, body, status = 200) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  page.on('console', m => { if (['error', 'warning'].includes(m.type()) && !(status !== 200 && /Failed to load resource/.test(m.text()))) errs.push(`${tag} ${m.type()}: ${m.text()}`); });
  page.on('pageerror', e => errs.push(`${tag} pageerror: ${e.message}`));
  page.on('requestfailed', r => { if (!r.url().includes('fonts.g')) errs.push(`${tag} reqfail: ${r.url()}`); });
  await page.route('**/data/meeting.json', route => status === 200
    ? route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) })
    : route.fulfill({ status, contentType: 'text/plain', body: 'nope' }));
  return { ctx, page };
}
const go = async (page, hash = 'meeting') => { await page.goto(`${BASE}#${hash}`, { waitUntil: 'load' }); await page.waitForSelector('h1'); await page.waitForTimeout(250); };
const clean = e => { const c = e.cloneNode(true); c.querySelectorAll('.av').forEach(a => a.remove()); return c.textContent.trim(); };   // 頭像是裝飾用的單字（aria-hidden），不算內容
const texts = (page, sel) => page.$$eval(sel, els => els.map(e => { const c = e.cloneNode(true); c.querySelectorAll('.av').forEach(a => a.remove()); return c.textContent.trim(); }));
const vis = (page, sel) => page.$eval(sel, e => getComputedStyle(e).display !== 'none' && !e.hidden).catch(() => false);
const overflow = page => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const isPressed = (page, label) => page.$$eval('.seg button', (bs, l) => { const b = bs.find(x => x.textContent.trim() === l); return b ? b.getAttribute('aria-pressed') === 'true' : null; }, label);

async function dayView(page, kind) {
  eq(await page.title(), '每日會議｜台股情報中心', `${kind} title`);
  eq(await page.$eval('h1', e => e.textContent), '每日會議', `${kind} h1`);
  // 選單
  const navCur = await page.$$eval('#nav button, #tabbar button', bs => bs.filter(b => b.getAttribute('aria-current') === 'page').map(b => b.textContent.trim()));
  ok(navCur.length >= 1 && navCur.every(t => t === '每日會議'), `${kind} nav current ${navCur}`);
  // 預設：最新一天
  const opts = await texts(page, 'select[aria-label="日期"] option');
  eq(opts, ['2026-12-31', '2026-12-30', '2026-12-29'].map((d, i) => `${dl(d)} · ${[5, 3, 0][i]} 組發言`), `${kind} day options`);
  eq(await page.$eval('select[aria-label="日期"]', s => s.value), '2026-12-31', `${kind} default day`);
  ok(await vis(page, '.dgrp'), `${kind} day picker visible`);
  ok(!(await vis(page, '.seg[aria-label="想法狀態"]')), `${kind} idea filter hidden in day view`);
  eq(await isPressed(page, '當天會議'), true, `${kind} day tab pressed`);
  eq(await page.$eval('.row .muted', e => e.textContent), '5 / 6 組發言 · 等你處理 3 件', `${kind} count`);
  ok((await page.$eval('.hint', e => e.textContent)).includes('最近整理：2026-12-31 19:23'), `${kind} hint has built time`);
  // 開場
  eq(await page.$eval('.bubble', e => e.textContent), FIX.meetings[0].opening, `${kind} opening`);
  eq(await texts(page, '.card .sub'), ['今天的重點', '今天做了什麼'], `${kind} subheads`);
  eq(await texts(page, '.card:nth-child(1) .bul li'), FIX.meetings[0].highlights, `${kind} highlights`);
  // 各組
  eq(await texts(page, '.gcard h3'), ['台海期權照舊', '進出場忙碌中', '新聞組有想法', '研究組還沒回覆', '選股組等你決定', '學習組有想法'], `${kind} group headers`);
  eq(await texts(page, '.gcard.none h3'), ['研究組還沒回覆'], `${kind} none card`);
  eq(await page.$$eval('.gcard', gs => gs.map(g => g.querySelectorAll('.bul li').length)), [0, 0, 3, 0, 1, 2], `${kind} linked ideas per group`);
  ok((await page.$$eval('.gcard', gs => gs[2].textContent)).includes('用自家新聞流抽'), `${kind} news card lists idea title`);
  ok((await page.$$eval('.gcard .said', ss => ss[2].textContent)).startsWith('（範例）「事實」那一側'), `${kind} said text`);
  const cols = await page.$eval('.mt-grid', g => getComputedStyle(g).gridTemplateColumns.split(' ').length);
  if (kind === 'desktop') ok(cols >= 2, `desktop grid columns ${cols}`); else eq(cols, 1, `${kind} grid columns`);
  // 等你處理
  eq(await page.$$eval('.card h2', hs => hs.map(h => h.firstChild.textContent)), ['統籌開場', '各組發言', '等你處理', '統籌筆記'], `${kind} card titles`);
  const asks = await page.$$eval('.card:nth-child(3) .list > li', ls => ls.map(l => ({ kind: l.querySelector('.chip').textContent, t: l.querySelector('b').textContent, from: [...l.querySelectorAll('.meta .chip')].map(c => c.textContent) })));
  eq(asks.map(a => a.kind), ['要你動手', '要決定', '要你確認'], `${kind} ask kinds`);
  eq(asks[0].from, ['學習組', '台海期權'], `${kind} ask from`);
  eq(asks[2].from, ['統籌'], `${kind} lead ask from`);
  // 筆記
  eq(await texts(page, '.card:nth-child(4) .bul li'), FIX.meetings[0].actions, `${kind} actions`);
  eq(await page.$eval('.card:nth-child(4) .note', e => e.textContent), FIX.meetings[0].closing, `${kind} closing`);
}

async function otherDays(page, kind) {
  await page.click('button[aria-label="前一天"]'); await page.waitForTimeout(100);
  eq(await page.$eval('select[aria-label="日期"]', s => s.value), '2026-12-30', `${kind} prev -> 12/30`);
  eq(await page.$$eval('.gcard', g => g.length), 4, `${kind} 12/30 cards`);
  eq(await page.$eval('.row .muted', e => e.textContent), '3 / 4 組發言 · 等你處理 0 件', `${kind} 12/30 count`);
  ok((await texts(page, '.card:nth-child(3) .empty')).includes('今天沒有需要你決定的事。'), `${kind} 12/30 no asks text`);
  eq(await page.$$eval('.card h2', hs => hs.map(h => h.firstChild.textContent)), ['統籌開場', '各組發言', '等你處理', '統籌筆記'], `${kind} 12/30 cards (closing only)`);
  eq(await page.$$eval('.card:nth-child(4) .bul', u => u.length), 0, `${kind} 12/30 no actions list`);
  eq(await page.$$eval('.gcard .said', s => s.length), 2, `${kind} 12/30 said only where present`);
  await page.click('button[aria-label="前一天"]'); await page.waitForTimeout(100);
  eq(await page.$eval('select[aria-label="日期"]', s => s.value), '2026-12-29', `${kind} prev -> 12/29`);
  eq(await page.$$eval('.gcard', g => g.length), 0, `${kind} 12/29 no cards`);
  ok((await texts(page, '.empty')).includes('這天沒有各組發言紀錄'), `${kind} 12/29 empty groups text`);
  eq(await page.$$eval('.card h2', hs => hs.map(h => h.firstChild.textContent)), ['統籌開場', '各組發言', '等你處理'], `${kind} 12/29 no notes card`);
  ok(await page.$eval('button[aria-label="前一天"]', b => b.disabled), `${kind} prev disabled at oldest`);
  await page.click('button[aria-label="後一天"]'); await page.click('button[aria-label="後一天"]'); await page.waitForTimeout(100);
  eq(await page.$eval('select[aria-label="日期"]', s => s.value), '2026-12-31', `${kind} back to newest`);
  ok(await page.$eval('button[aria-label="後一天"]', b => b.disabled), `${kind} next disabled at newest`);
  await page.selectOption('select[aria-label="日期"]', '2026-12-30'); await page.waitForTimeout(100);
  eq(await page.$$eval('.gcard', g => g.length), 4, `${kind} select day`);
  await page.selectOption('select[aria-label="日期"]', '2026-12-31'); await page.waitForTimeout(100);
}

async function ideasView(page, kind) {
  await page.click('.seg button:text-is("想法板")'); await page.waitForTimeout(150);
  ok(!(await vis(page, '.dgrp')), `${kind} day picker hidden in ideas view`);
  ok(await vis(page, '.seg[aria-label="想法狀態"]'), `${kind} idea filter visible`);
  eq(await texts(page, '.tbl th'), ['想法', '提出', '類型', '狀態', '首次', '更新', '統籌看法／進度'], `${kind} ideas headers`);
  const order = ['用自家新聞流抽', '往前記錄事件日', '量公布瞬間的滑價', '逆勢榜也加 3 天內欄位', '第一批假設重測', '央行解析結果多記一欄時間', '部位大小比較'];
  const titles = async () => page.$$eval('.tbl tbody tr', rs => rs.map(r => r.querySelector('td b').textContent));
  const has = (all, want) => want.every((w, i) => all[i] && all[i].includes(w));
  ok(has(await titles(), order), `${kind} ideas order ${JSON.stringify(await titles())}`);
  eq(await page.$eval('.row .muted', e => e.textContent), '7 則想法', `${kind} ideas count all`);
  const rows = await page.$$eval('.tbl tbody tr', rs => rs.map(r => [...r.children].map(td => { const c = td.cloneNode(true); c.querySelectorAll('.av').forEach(a => a.remove()); return c.textContent.trim(); })));
  eq(rows[0].slice(1, 6), ['新聞組', '想法', '討論中', '12/31', '12/31'], `${kind} idea row 1 cells`);
  eq(rows[5].slice(1, 6), ['新聞組', '想法', '排入待辦', '12/30', '12/30'], `${kind} idea without upd shows first`);
  eq(rows[1][6], '只記錄、不影響現有程式；等使用者點頭。', `${kind} idea note`);
  eq(rows[3][6], '', `${kind} idea without note is blank`);
  // 篩選
  await page.click('.seg button:text-is("進行中")'); await page.waitForTimeout(100);
  ok(has(await titles(), ['用自家新聞流抽', '往前記錄事件日', '逆勢榜也加 3 天內欄位', '第一批假設重測', '央行解析結果多記一欄時間']), `${kind} open filter ${JSON.stringify(await titles())}`);
  eq(await page.$eval('.row .muted', e => e.textContent), '5 則想法', `${kind} open count`);
  await page.click('.seg button:text-is("已完成／暫緩")'); await page.waitForTimeout(100);
  ok(has(await titles(), ['量公布瞬間的滑價', '部位大小比較']), `${kind} closed filter ${JSON.stringify(await titles())}`);
  eq(await page.$eval('.row .muted', e => e.textContent), '2 則想法', `${kind} closed count`);
  eq(await page.evaluate(() => localStorage.getItem('twc:mt')), '{"view":"ideas","f":"closed"}', `${kind} persisted state`);
  await page.click('.seg button:text-is("全部")'); await page.waitForTimeout(100);
}

(async () => {
  const browser = await chromium.launch();
  const desk = { viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 };
  const mob = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true };

  for (const [kind, opts] of [['desktop', desk], ['mobile', mob]]) {
    const { ctx, page } = await mk(browser, kind, opts, FIX);
    await go(page);
    if (kind === 'desktop') {
      const labels = await texts(page, '#nav button');
      eq(labels, ['台海期權', '進出場', '新聞組', '研究組', '選股組', '每日會議'], 'rail has six items, meeting last');
    } else {
      const labels = await texts(page, '#tabbar button');
      eq(labels, ['台海期權', '進出場', '新聞組', '研究組', '選股組', '每日會議'], 'tabbar has six items, meeting last');
      eq(await page.$$eval('#tabbar button', bs => bs.map(b => { const t = [...b.childNodes].find(n => n.nodeType === 3); const r = document.createRange(); r.selectNodeContents(t); return r.getClientRects().length; })), [1, 1, 1, 1, 1, 1], 'tabbar labels each fit on one line');
    }
    await dayView(page, kind);
    ok((await overflow(page)) <= 0, `${kind} no horizontal overflow (day view): ${await overflow(page)}`);
    await page.screenshot({ path: path.join(SHOT, `mt_${kind}_day.png`), fullPage: true });
    await otherDays(page, kind);
    await ideasView(page, kind);
    ok((await overflow(page)) <= 0, `${kind} no horizontal overflow (ideas view): ${await overflow(page)}`);
    await page.screenshot({ path: path.join(SHOT, `mt_${kind}_ideas.png`), fullPage: true });
    // 記住檢視：切到想法板＋進行中，重新整理後還在
    await page.click('.seg button:text-is("進行中")'); await page.waitForTimeout(100);
    await go(page);
    eq(await isPressed(page, '想法板'), true, `${kind} view persisted`);
    eq(await isPressed(page, '進行中'), true, `${kind} filter persisted`);
    eq(await page.$$eval('.tbl tbody tr', r => r.length), 5, `${kind} persisted filter rows`);
    // 其他頁籤不受影響：從選單點回選股組再回來
    await page.evaluate(() => { location.hash = 'picks'; }); await page.waitForTimeout(500);
    eq(await page.$eval('h1', e => e.textContent), '選股組', `${kind} picks still loads`);
    await page.evaluate(() => { location.hash = 'meeting'; }); await page.waitForTimeout(300);
    eq(await page.$eval('h1', e => e.textContent), '每日會議', `${kind} back to meeting`);
    await ctx.close();
  }

  // 壞掉的記憶值：退回預設
  {
    const { ctx, page } = await mk(browser, 'badstore', desk, FIX);
    await page.addInitScript(() => localStorage.setItem('twc:mt', '{"view":"zzz","f":"zzz"}'));
    await go(page);
    eq(await isPressed(page, '當天會議'), true, 'bad stored view -> day');
    await page.click('.seg button:text-is("想法板")'); await page.waitForTimeout(100);
    eq(await isPressed(page, '全部'), true, 'bad stored filter -> all');
    await ctx.close();
  }

  // 檔案不存在（還沒開過會）：空狀態，不當錯誤
  for (const [tag, status] of [['404', 404], ['500', 500]]) {
    const { ctx, page } = await mk(browser, tag, desk, null, status);
    await go(page);
    eq(await page.$$eval('.empty', e => e.map(x => x.textContent)), ['還沒有會議紀錄。統籌每天傍晚會向各組收集想法，整理好之後跟每日報告一起更新在這裡。'], `${tag} empty state`);
    eq(await page.$$eval('.seg', s => s.length), 0, `${tag} no controls`);
    await ctx.close();
  }
  { // 空內容
    const { ctx, page } = await mk(browser, 'emptydoc', desk, { v: 1, built: '2026-12-31 19:23', meetings: [], ideas: [] });
    await go(page);
    ok((await texts(page, '.empty'))[0].startsWith('還沒有會議紀錄'), 'empty doc shows empty state');
    await ctx.close();
  }

  // 資料裡有不認識的組別／狀態／類型：照樣顯示、不報錯
  {
    const odd = JSON.parse(JSON.stringify(FIX));
    odd.meetings[0].groups.push({ id: 'ghost', state: 'weird', said: '未知組別也要顯示', ideas: ['i-099'] });
    odd.ideas.push({ id: 'i-099', title: '未知狀態的想法', from: 'ghost', tag: '奇怪', first: '2026-12-31', status: 'weird' });
    const { ctx, page } = await mk(browser, 'odd', desk, odd);
    await go(page);
    eq(await page.$$eval('.gcard', g => g.length), 7, 'odd: 7 cards');
    eq((await texts(page, '.gcard h3'))[6], 'ghost還沒回覆', 'odd: unknown group falls back to id + 未回覆');
    eq(await page.$$eval('.gcard.none', g => g.length), 2, 'odd: unknown state counts as none');
    ok((await page.$$eval('.gcard', g => g[6].querySelector('.bul li').textContent)).includes('未知狀態的想法'), 'odd: linked idea shown');
    await page.click('.seg button:text-is("想法板")'); await page.waitForTimeout(100);
    eq(await page.$$eval('.tbl tbody tr', r => r.length), 8, 'odd: 8 idea rows');
    await ctx.close();
  }

  // 窄螢幕：360、320 的選單列與頁面不溢出
  for (const w of [360, 320]) {
    const { ctx, page } = await mk(browser, `w${w}`, { viewport: { width: w, height: 740 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true }, FIX);
    await go(page);
    ok((await overflow(page)) <= 0, `w${w} no horizontal overflow (day): ${await overflow(page)}`);
    const lines = await page.$$eval('#tabbar button', bs => bs.map(b => { const t = [...b.childNodes].find(n => n.nodeType === 3); const r = document.createRange(); r.selectNodeContents(t); return r.getClientRects().length; }));
    eq(lines, [1, 1, 1, 1, 1, 1], `w${w} tabbar labels on one line`);
    await page.click('.seg button:text-is("想法板")'); await page.waitForTimeout(100);
    ok((await overflow(page)) <= 0, `w${w} no horizontal overflow (ideas): ${await overflow(page)}`);
    if (w === 320) await page.screenshot({ path: path.join(SHOT, `mt_w320.png`) });
    await ctx.close();
  }

  // 深色模式截圖（桌面＋手機）
  for (const [kind, o] of [['desktop', desk], ['mobile', mob]]) {
    const { ctx, page } = await mk(browser, `dark-${kind}`, { ...o, colorScheme: 'dark' }, FIX);
    await go(page);
    await page.screenshot({ path: path.join(SHOT, `mt_${kind}_dark_day.png`), fullPage: true });
    await page.click('.seg button:text-is("想法板")'); await page.waitForTimeout(100);
    await page.screenshot({ path: path.join(SHOT, `mt_${kind}_dark_ideas.png`), fullPage: true });
    await ctx.close();
  }

  console.log('FAILS', JSON.stringify(fails, null, 1));
  console.log('ERRORS', JSON.stringify(errs, null, 1));
  await browser.close();
  process.exit(fails.length || errs.length ? 1 : 0);
})();
