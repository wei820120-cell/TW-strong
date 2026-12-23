const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch(); const errs = [];
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1, colorScheme: 'dark' }); const pg = await ctx.newPage();
  pg.on('console', m => { if (['error', 'warning'].includes(m.type())) errs.push(m.type() + ': ' + m.text()); }); pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  await pg.goto('http://localhost:8765/test.html#futures'); await pg.waitForSelector('.chartbox svg'); await pg.waitForTimeout(300);
  await pg.selectOption('select[aria-label="日期"]', '2026-12-16'); await pg.waitForTimeout(300);
  await pg.screenshot({ path: 'shot_dark_futures.png' });
  await pg.evaluate(() => { location.hash = 'trade'; }); await pg.waitForTimeout(400);
  await pg.evaluate(() => { location.hash = 'picks'; }); await pg.waitForTimeout(400);
  console.log('ERR', JSON.stringify(errs)); await browser.close();
})();
