const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const errs = [];
  page.on('console', m => { if (['error', 'warning'].includes(m.type())) errs.push(m.type() + ': ' + m.text()); });
  page.on('pageerror', e => errs.push('pageerror: ' + e.message));
  page.on('requestfailed', r => { if (!r.url().includes('fonts.g')) errs.push('reqfail: ' + r.url()); });
  await page.goto('http://localhost:8765/test.html#futures', { waitUntil: 'load' });
  await page.waitForSelector('.chartbox svg', { timeout: 15000 });
  await page.waitForTimeout(400);
  const info = await page.evaluate(() => ({
    title: document.title, h1: document.querySelector('h1')?.textContent,
    candles: document.querySelectorAll('svg .body').length, markers: document.querySelectorAll('svg .mk').length,
    readout: document.querySelector('.readout')?.textContent, kpis: document.querySelectorAll('.kpi').length,
    navCur: [...document.querySelectorAll('#nav button')].map(b => b.textContent + (b.getAttribute('aria-current') ? '*' : '')).join(','),
  }));
  console.log('FUTURES', JSON.stringify(info));
  await page.screenshot({ path: 'shot_futures_desktop.png', fullPage: false });
  // 互動：1 分、日K、加權指數、夜盤日期
  for (const t of ['1分', '日K', '15分']) { await page.click(`.seg button:text-is("${t}")`); await page.waitForTimeout(150); console.log(t, await page.evaluate(() => document.querySelectorAll('svg .body').length)); }
  await page.click('.seg button:text-is("加權指數")'); await page.waitForTimeout(200);
  console.log('TWII', await page.evaluate(() => ({ paths: document.querySelectorAll('svg path.ln').length, vol: document.querySelectorAll('svg .volbar').length, readout: document.querySelector('.readout')?.textContent })));
  await page.screenshot({ path: 'shot_twii_desktop.png' });
  await page.click('.seg button:text-is("微台")'); await page.waitForTimeout(150);
  // 選夜盤日期
  const nightDate = await page.evaluate(() => { const o = [...document.querySelectorAll('select option')].map(x => x.value); return o.find(v => v === '2026-12-10'); });
  await page.selectOption('select[aria-label="日期"]', nightDate); await page.waitForTimeout(150);
  await page.click('.seg button:text-is("夜盤")'); await page.waitForTimeout(250);
  console.log('NIGHT', await page.evaluate(() => ({ candles: document.querySelectorAll('svg .body').length, readout: document.querySelector('.readout')?.textContent })));
  // 十字線 hover
  await page.click('.seg button:text-is("日盤")'); await page.selectOption('select[aria-label="日期"]', '2026-12-16'); await page.click('.seg button:text-is("5分")'); await page.waitForTimeout(200);
  const box = await page.locator('.chartbox svg').first().boundingBox();
  await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.4); await page.waitForTimeout(150);
  console.log('HOVER', await page.evaluate(() => document.querySelector('.readout')?.textContent));
  for (const id of ['trade', 'news', 'research', 'picks']) {
    await page.evaluate(i => { location.hash = i; }, id); await page.waitForTimeout(500);
    const r = await page.evaluate(() => ({ h1: document.querySelector('h1')?.textContent, tables: document.querySelectorAll('table').length, rows: document.querySelectorAll('tbody tr').length, lis: document.querySelectorAll('li').length, details: document.querySelectorAll('details').length, empty: document.querySelector('.empty')?.textContent }));
    console.log(id.toUpperCase(), JSON.stringify(r));
  }
  await page.screenshot({ path: 'shot_picks_desktop.png' });
  console.log('ERRORS', JSON.stringify(errs, null, 1));
  await browser.close();
})();
