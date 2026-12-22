// Keep the platform's own sign-in and download UI. Never inspect cookies, tokens or network traffic.
const fs = require('node:fs/promises');
const path = require('node:path');
const { randomUUID } = require('node:crypto');
const { chromium } = require('./browser_test_runtime.cjs');

async function receive(download, folder) {
  const name = download.suggestedFilename();
  if (!/\.pdf$/i.test(name)) return;
  const stem = name.slice(0, -4).replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').trim().slice(0, 115) || '教材';
  const tmp = path.join(folder, randomUUID() + '.part');
  try {
    await download.saveAs(tmp);
    const file = await fs.open(tmp, 'r');
    const header = Buffer.alloc(1024);
    try { await file.read(header); } finally { await file.close(); }
    if (!header.includes('%PDF-')) throw new Error('Invalid PDF');
    for (let i = 0; i < 1000; i++) {
      const dest = path.join(folder, stem + (i ? ' (' + i + ')' : '') + '.pdf');
      try {
        await fs.link(tmp, dest);
        return;
      } catch (err) {
        if (err.code !== 'EEXIST') throw err;
      }
    }
    throw new Error('Too many copies');
  } finally {
    await fs.rm(tmp, {force: true});
  }
}

async function main(url, folder) {
  if (new URL(url).origin !== 'https://basic.smartedu.cn') throw new Error('Invalid platform');
  const browser = await chromium.launch({channel: 'msedge', headless: false})
    .catch(() => chromium.launch({headless: false}));
  const context = await browser.newContext({acceptDownloads: true, viewport: null});
  const tasks = new Set();
  context.on('page', page => {
    page.on('download', download => {
      const task = receive(download, folder).catch(() => {
        if (!page.isClosed()) return page.evaluate(() => alert('未能保存 PDF，请检查下载是否完成及目录是否可写。')).catch(() => {});
      }).finally(() => tasks.delete(task));
      tasks.add(task);
    });
    page.on('close', async () => {
      if (context.pages().length) return;
      await Promise.allSettled(tasks);
      await browser.close().catch(() => {});
    });
  });
  const page = await context.newPage();
  await page.goto(url, {waitUntil: 'domcontentloaded', timeout: 60000}).catch(() => {});
}

if (require.main === module) main(process.argv[2], process.argv[3]).catch(() => process.exit(1));
module.exports = { receive };
