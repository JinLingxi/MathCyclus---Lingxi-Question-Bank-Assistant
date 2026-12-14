// Resolve Playwright without depending on a specific Windows profile.
const fs = require('node:fs');
const path = require('node:path');

function playwrightPath() {
  if (process.env.MATHCYCLUS_PLAYWRIGHT_MODULE) return process.env.MATHCYCLUS_PLAYWRIGHT_MODULE;
  for (const name of ['playwright', 'playwright-core']) {
    try { return require.resolve(name); } catch (error) {
      if (error.code !== 'MODULE_NOT_FOUND') throw error;
    }
  }
  if (process.env.LOCALAPPDATA) {
    const links = path.join(process.env.LOCALAPPDATA, 'ms-playwright', '.links');
    if (fs.existsSync(links)) {
      for (const file of fs.readdirSync(links)) {
        const candidate = fs.readFileSync(path.join(links, file), 'utf8').trim();
        if (path.isAbsolute(candidate) && fs.existsSync(candidate)) return candidate;
      }
    }
  }
  throw new Error('请安装 Playwright 或指定 MATHCYCLUS_PLAYWRIGHT_MODULE。');
}

module.exports = require(playwrightPath());
