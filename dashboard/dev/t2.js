const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch();
  const errs = [];
  const mk = async (w, h) => { const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1, hasTouch: w < 600 }); const page = await ctx.newPage();
    page.on('console', m => { if (['error', 'warning'].includes(m.type())) errs.push(m.type() + ': ' + m.text()); }); page.on('pageerror', e => errs.push('pageerror: ' + e.message)); return page; };
  const ph = await mk(390, 844);
  await ph.goto('http://localhost:8765/test.html#futures'); await ph.waitForSelector('.chartbox svg'); await ph.waitForTimeout(400);
  await ph.screenshot({ path: 'shot_futures_phone.png' });
  const o = await ph.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  console.log('PHONE futures overflow?', JSON.stringify(o));
  for (const id of ['trade', 'news', 'research', 'picks']) { await ph.evaluate(i => { location.hash = i; }, id); await ph.waitForTimeout(450); console.log(id, JSON.stringify(await ph.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth })))); }
  await ph.evaluate(() => { location.hash = 'research'; }); await ph.waitForTimeout(400);
  await ph.screenshot({ path: 'shot_research_phone.png' });
  const dt = await mk(1280, 900);
  await dt.goto('http://localhost:8765/test.html#futures'); await dt.waitForSelector('.chartbox svg'); await dt.waitForTimeout(300);
  await dt.screenshot({ path: 'shot_futures_desktop2.png' });
  await dt.selectOption('select[aria-label="日期"]', '2026-12-11'); await dt.click('.seg button:text-is("5分")'); await dt.waitForTimeout(300);
  await dt.screenshot({ path: 'shot_futures_1211.png' });
  console.log('ERRORS', JSON.stringify(errs));
  await browser.close();
})();
