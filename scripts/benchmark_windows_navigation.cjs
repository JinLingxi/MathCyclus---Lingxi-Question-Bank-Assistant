// Time the Windows launch path and test the local UI without submitting edits.
const assert = require('node:assert/strict');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');

const root = path.resolve(__dirname, '..');
const python = path.join(root, '.venv', 'Scripts', 'python.exe');
const launcher = path.join(root, '启动程序.py');
const profileRunner = path.join(root, 'scripts', 'profile_browse_runner.py');
const localLinks = path.join(process.env.LOCALAPPDATA, 'ms-playwright', '.links');
const edge = path.join(process.env['ProgramFiles(x86)'], 'Microsoft', 'Edge', 'Application', 'msedge.exe');
const { chromium } = require(process.env.MATHCYCLUS_PLAYWRIGHT_MODULE
  || fs.readFileSync(path.join(localLinks, fs.readdirSync(localLinks)[0]), 'utf8').trim());
const timeout = 60000;
const elapsed = start => Math.round(performance.now() - start);

async function availablePort() {
  const listener = net.createServer();
  const port = await new Promise((resolve, reject) => {
    listener.once('error', reject);
    listener.listen(0, '127.0.0.1', () => resolve(listener.address().port));
  });
  await new Promise(resolve => listener.close(resolve));
  return port;
}

function serverReady(url) {
  return new Promise(resolve => {
    const request = http.get(url + '/_stcore/health', { agent: false }, response => {
      response.resume();
      resolve(response.statusCode === 200);
    });
    request.on('error', () => resolve(false));
    request.setTimeout(1000, () => request.destroy());
  });
}

function listenerPid(port) {
  const sockets = spawnSync('netstat.exe', ['-ano', '-p', 'TCP'], { encoding: 'utf8', windowsHide: true });
  const listener = sockets.stdout?.match(new RegExp(`^\\s*TCP\\s+127\\.0\\.0\\.1:${port}\\s+0\\.0\\.0\\.0:0\\s+\\S+\\s+(\\d+)`, 'm'));
  return listener ? Number(listener[1]) : undefined;
}

async function run(browser) {
  const port = await availablePort();
  const url = `http://127.0.0.1:${port}`;
  const profiling = process.env.MATHCYCLUS_BENCH_PROFILE === '1';
  const args = profiling ? [profileRunner, '--launch'] : [launcher];
  args.push('--port', String(port), '--headless', '--address', '127.0.0.1');
  const database = process.env.MATHCYCLUS_BENCH_DB;
  const env = { ...process.env, PYTHONUTF8: '1', PIP_NO_INDEX: '1' };
  if (database) {
    assert(profiling, 'Snapshot benchmarks require profiling mode');
    const snapshot = path.resolve(database);
    assert(path.dirname(snapshot) === path.join(root, 'data', 'smoke') && fs.statSync(snapshot).isFile(),
      'Benchmark database must be an isolated file under data/smoke');
    env.MATHCYCLUS_BENCH_DB = snapshot;
  }
  const watcher = process.env.MATHCYCLUS_BENCH_WATCHER;
  if (watcher) {
    assert(['auto', 'none'].includes(watcher));
    args.push('--file-watcher', watcher);
  }
  const mobile = process.env.MATHCYCLUS_BENCH_MOBILE === '1';
  const page = await browser.newPage({ viewport: mobile ? { width: 390, height: 844 } : { width: 1600, height: 1000 } });
  page.setDefaultTimeout(timeout);
  const metrics = page.locator('[data-testid="stMetric"]').first();
  const sidebar = page.locator('[data-testid="stSidebar"]');
  const title = page.locator('.mc-db-browse-title').first();
  let navigation;
  let statisticsMetricVisible;
  await page.exposeBinding('reportStatisticsMetric', () => {
    statisticsMetricVisible ??= performance.now();
  });
  await page.exposeBinding('reportBrowseCard', (_source, visit) => {
    if (navigation?.visit === visit && !navigation.domVisible) navigation.domVisible = performance.now();
  });
  await page.addInitScript(() => {
    let pending = false;
    let reportedMetric = false;
    new MutationObserver(() => {
      if (!reportedMetric && document.querySelector('[data-testid="stMetric"]')) {
        reportedMetric = true;
        requestAnimationFrame(() => window.reportStatisticsMetric());
      }
      const visit = window.benchmarkBrowseVisit;
      if (!visit || pending || !document.querySelector('.mc-db-browse-title')) return;
      pending = true;
      requestAnimationFrame(() => {
        pending = false;
        const card = document.querySelector('.mc-db-browse-title');
        if (window.benchmarkBrowseVisit === visit && card?.getClientRects().length) {
          window.benchmarkBrowseVisit = 0;
          window.reportBrowseCard(visit);
        }
      });
    }).observe(document, { childList: true, subtree: true });
  });
  let visit = 0;
  page.on('websocket', socket => {
    if (!socket.url().endsWith('/_stcore/stream')) return;
    socket.on('framesent', () => {
      if (navigation && !navigation.sent) navigation.sent = performance.now();
    });
    socket.on('framereceived', ({ payload }) => {
      if (!navigation?.sent) return;
      const now = performance.now();
      if (!navigation.received) navigation.received = now;
      if (!navigation.cardFrame && payload.includes("class='mc-db-browse-title'>")) {
        navigation.cardFrame = now;
      }
    });
  });
  const started = performance.now();
  let interpreter = python;
  if (!fs.existsSync(interpreter)) {
    const probe = spawnSync('py.exe', ['-3', '-c', 'import sys'], { windowsHide: true });
    interpreter = probe.status === 0 ? 'py.exe' : 'python.exe';
    if (interpreter === 'py.exe') args.unshift('-3');
  }
  const command = spawn(interpreter, args, {
    cwd: root, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
    env,
  });
  let output = '';
  command.stdout.on('data', chunk => { output += chunk; });
  command.stderr.on('data', chunk => { output += chunk; });
  try {
    while (true) {
      assert(command.exitCode === null, output);
      assert(elapsed(started) < timeout, output);
      if (await serverReady(url)) break;
      await delay(50);
    }
    const serverMs = elapsed(started);
    await page.goto(url, { waitUntil: 'commit' });
    await metrics.waitFor();
    const startupMs = elapsed(started);
    await page.locator('iframe[srcdoc*="各类题目的数量与占比"]').waitFor({ state: 'attached' });
    const startupChartsMs = elapsed(started);
    const startupFirstMetricMs = statisticsMetricVisible ? Math.round(statisticsMetricVisible - started) : startupMs;
    assert.equal(await page.locator('[data-testid="stMetric"]').count(), 6);
    if (mobile) return { serverMs, startupMs, startupFirstMetricMs, startupChartsMs };

    async function browse() {
      const nextVisit = ++visit;
      await page.evaluate(value => { window.benchmarkBrowseVisit = value; }, nextVisit);
      const start = performance.now();
      navigation = { visit: nextVisit };
      await sidebar.getByText(/全局浏览/).first().click();
      await title.waitFor();
      const locatorVisible = performance.now();
      const { sent, received, cardFrame, domVisible } = navigation;
      const visible = domVisible ?? locatorVisible;
      navigation = undefined;
      return {
        totalMs: Math.round(visible - start),
        clickToRequestMs: sent ? Math.round(sent - start) : null,
        requestToFirstFrameMs: received ? Math.round(received - sent) : null,
        requestToCardFrameMs: cardFrame ? Math.round(cardFrame - sent) : null,
        cardFrameToVisibleMs: cardFrame ? Math.round(visible - cardFrame) : null,
        visibilitySource: domVisible ? 'dom-frame' : 'locator',
        locatorWaitMs: Math.round(locatorVisible - start),
        requestToCardMs: sent ? Math.round(visible - sent) : null,
      };
    }

    async function filter(from, to) {
      const original = await title.textContent();
      await page.getByText(from, { exact: true }).first().click();
      const start = performance.now();
      await page.getByRole('option', { name: to, exact: true }).click();
      await page.waitForFunction(previous => {
        const card = document.querySelector('.mc-db-browse-title');
        return card && card.textContent !== previous && card.getBoundingClientRect().height > 0;
      }, original);
      return elapsed(start);
    }

    const firstBrowse = await browse();
    const firstFilterMs = await filter('全部年份', '2026');
    await filter('2026', '全部年份');
    await sidebar.getByText(/数据统计/).first().click();
    await metrics.waitFor();
    await title.waitFor({ state: 'hidden' });
    const repeatBrowse = await browse();
    const repeatFilterMs = await filter('全部年份', '2026');
    assert.deepEqual(await page.locator('[data-testid="stException"]').allTextContents(), []);
    const serverProfiles = [...output.matchAll(/^MATHCYCLUS_PROFILE (.+)$/gm)].map(match => JSON.parse(match[1]));
    return { serverMs, startupMs, startupFirstMetricMs, startupChartsMs, firstBrowseMs: firstBrowse.totalMs,
      repeatBrowseMs: repeatBrowse.totalMs, firstFilterMs, repeatFilterMs, firstBrowse, repeatBrowse, serverProfiles };
  } catch (error) {
    error.message += '\n' + output;
    throw error;
  } finally {
    await page.close();
    // Stop only the listener on this run's temporary port.
    const pid = listenerPid(port);
    if (pid) process.kill(pid);
    command.stdout.destroy();
    command.stderr.destroy();
    command.unref();
    for (let attempt = 0; attempt < 20 && await serverReady(url); attempt++) await delay(100);
    assert(!await serverReady(url), 'Benchmark server did not stop');
  }
}

(async () => {
  const rounds = Number(process.argv[2] ?? 3);
  assert(Number.isInteger(rounds) && rounds > 0);
  const browser = await chromium.launch({ headless: true, executablePath: edge });
  try {
    for (let round = 1; round <= rounds; round++) {
      fs.writeSync(1, JSON.stringify({ round, ...await run(browser) }) + '\n');
    }
  } finally {
    await browser.close();
  }
})().then(() => {
  process.exit(0);
}, error => {
  console.error(error);
  process.exit(1);
});
