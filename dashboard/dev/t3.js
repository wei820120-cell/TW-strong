const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch(); const errs = [];
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, hasTouch: true }); const ph = await ctx.newPage();
  ph.on('console', m => { if (['error', 'warning'].includes(m.type())) errs.push(m.type() + ': ' + m.text()); }); ph.on('pageerror', e => errs.push('pageerror: ' + e.message));
  await ph.goto('http://localhost:8765/test.html#futures'); await ph.waitForSelector('.chartbox svg'); await ph.waitForTimeout(300);
  await ph.selectOption('select[aria-label="日期"]', '2026-12-16'); await ph.waitForTimeout(300);
  await ph.screenshot({ path: 'shot_p_futures.png' });
  await ph.evaluate(() => { location.hash = 'trade'; }); await ph.waitForTimeout(500); await ph.screenshot({ path: 'shot_p_trade.png', fullPage: false });
  await ph.evaluate(() => { location.hash = 'news'; }); await ph.waitForTimeout(500); await ph.screenshot({ path: 'shot_p_news.png' });
  console.log('ERR', JSON.stringify(errs)); await browser.close();
})();
