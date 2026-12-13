
/** Browser smoke: version badge → About → history, with a synthetic office snapshot. */
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';

const appRoot = new URL('../', import.meta.url);
const vite = await createServer({
  configFile: fileURLToPath(new URL('vite.config.ts', appRoot)),
  server: { host: '127.0.0.1', port: 0 },
  logLevel: 'error',
});
let browser;
try {
  await vite.listen();
  browser = await chromium.launch({
    headless: true,
    executablePath: process.env.HABBLAUD_CHROMIUM || undefined,
  });
  for (const viewport of [{ width: 1280, height: 820 }, { width: 390, height: 780 }]) {
    const page = await browser.newPage({ viewport });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(new URL('?mock=1', vite.resolvedUrls.local[0]).href);
    await page.waitForFunction(() => Boolean(window.habblaud?.store?.liveSnapshot));
    // Mock mode ordinarily hides the version badge. Add only synthetic version metadata.
    await page.evaluate(() => {
      const store = window.habblaud.store;
      const snapshot = store.liveSnapshot;
      store.disconnect();
      store.applySnapshot({ ...snapshot, meta: { ...snapshot.meta, version: '9.9.9-test' } });
    });

    await (viewport.width > 500 ? page.locator('.ui-version')
      : page.getByRole('button', { name: 'Настройки', exact: true })).click({ timeout: 5000 });
    const about = page.locator('#ui-about');
    const openButton = about.getByRole('button', { name: 'История изменений' });
    await openButton.waitFor();
    assert.equal(await about.locator('details:visible').count(), 0, 'About must remain short');
    await openButton.click();
    const dialog = page.getByRole('dialog', { name: 'История изменений' });
    await dialog.waitFor();
    const search = dialog.getByRole('searchbox', { name: 'Поиск по версиям и изменениям' });
    assert.equal(await search.evaluate(el => el === document.activeElement), true);
    const bounds = await dialog.boundingBox();
    assert.ok(bounds.x >= 0 && bounds.y >= 0 &&
      bounds.x + bounds.width <= viewport.width && bounds.y + bounds.height <= viewport.height);
    const entries = dialog.locator('details:visible');
    const allEntries = await entries.count();
    assert.ok(allEntries > 2 && await dialog.locator('details[open]:visible').count() === 1);
    const second = entries.nth(1);
    await second.locator('summary').click();
    assert.equal(await second.evaluate(el => el.open), true);
    await search.fill('zCoDe 10.12.2026');
    assert.ok(await entries.count() > 0 && await entries.count() < allEntries, 'case-insensitive multi-word search');
    assert.ok(await dialog.locator('details[open]:visible').count() > 0);
    await search.fill('___not-a-version___');
    await dialog.getByRole('status').getByText('Ничего не найдено').waitFor();
    assert.equal(await entries.count(), 0);
    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden', timeout: 5000 });
    assert.equal(await openButton.evaluate(el => el === document.activeElement), true);
    await openButton.click();
    assert.equal(await search.inputValue(), '');
    await dialog.getByRole('button', { name: 'Закрыть', exact: true }).click();
    await dialog.waitFor({ state: 'hidden' });
    assert.deepEqual(errors, []);
    await page.close();
    console.log('office-history browser: PASS', viewport);
  }
} finally {
  await browser?.close();
  await vite.close();
}
