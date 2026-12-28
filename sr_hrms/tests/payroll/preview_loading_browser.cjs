// Local QA only. Requires the small employee360 fixture and a running development server.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const password = process.env.PAYROLL_UAT_PASSWORD;
  if (!password) throw new Error('Provide the local QA password');
  const b = await chromium.launch({
    executablePath: process.env.PAYROLL_UAT_CHROMIUM || undefined,
    args: ['--disable-gpu'],
  });
  const url = 'http://127.0.0.1:18446';
  try {
    const p = await b.newPage({ locale: 'en-IN', viewport: { width: 1366, height: 820 } });
    assert(
      (
        await p.request.post(url + '/api/method/login', { form: { usr: 'Administrator', pwd: password } })
      ).ok()
    );
    const center = '.pay-center ';
    const opened = async () => p.locator(center + '.pc-cards').waitFor({ timeout: 45000 });
    const home = url + '/app/payroll-center';
    await p.goto(home, { waitUntil: 'domcontentloaded' });
    await p.locator(center + '.pc-loading input').waitFor({ timeout: 15000 });
    assert.equal(await p.locator(center + '[data-pc=eligible]').count(), 0);
    const initial = await p.locator(center + '.pc-loading tbody tr').count();
    assert(initial > 0);
    await p.locator(center + '.pc-loading input').fill('NO-EMPLOYEE-QA-404');
    assert.equal(await p.locator(center + '.pc-loading tbody tr').count(), 0);
    await opened();
    assert.equal(await p.locator(center + '.pc-search input').inputValue(), 'NO-EMPLOYEE-QA-404');
    await p.locator(center + '.pc-search input').fill('');
    console.log('PASS initial loading, disabled actions, retained search');
    const reload = () => p.locator(center + '[data-pc=refresh]').click();
    await p.evaluate(() => {
      const orig = frappe.call;
      const invoke = (method, args) =>
        orig({ method: 'sr_hrms.services.payroll_center.' + method, type: 'POST', args }).then(
          (r) => r.message
        );
      window.testPreview = async () => {
        const month = document.querySelector('.pc-period input').value;
        const plan = await invoke('preview_plan', { month });
        const page = await invoke('overview', { month, offset: 0, roster_token: plan.roster_token });
        if (page.rows.length !== plan.rows.length || plan.rows.length < 2)
          throw Error('Use small local QA roster');
        window.qaStatus = 'ok';
        const copy = (v) => JSON.parse(JSON.stringify(v));
        frappe.call = function (opts, ...rest) {
          const m = opts?.method;
          if (m === 'sr_hrms.services.payroll_center.preview_plan')
            return Promise.resolve({ message: { ...copy(plan), offsets: [0, 1] } });
          if (m !== 'sr_hrms.services.payroll_center.overview') return orig.call(this, opts, ...rest);
          const off = Number(opts.args.offset),
            part = copy(page);
          part.next_offset = off ? null : 1;
          part.rows = off ? part.rows.slice(1) : part.rows.slice(0, 1);
          if (off && window.qaStatus === 'stale') part.roster_token = 'stale';
          if (off && window.qaStatus === 'duplicate') part.rows[0] = page.rows[0];
          if (off && window.qaStatus === 'missing') part.rows.pop();
          const delay = off ? 50 : 550;
          return new Promise((resolve) => setTimeout(() => resolve({ message: part }), delay));
        };
      };
    });
    await p.evaluate(() => window.testPreview());
    for (const issue of ['stale', 'duplicate', 'missing']) {
      await p.evaluate((v) => {
        window.qaStatus = v;
      }, issue);
      await reload();
      await p.locator('.pc-message').filter({ hasText: 'did not finish' }).waitFor();
      await p.waitForTimeout(700);
      assert.equal(await p.locator(center + '.pc-main button').count(), 0);
      console.log('PASS rejected ' + issue + ' page');
    }
    await p.evaluate(() => {
      window.qaStatus = 'ok';
    });
    await reload();
    await opened();
    assert((await p.locator('.pc-count').innerText()).startsWith(initial + ' shown'));
    for (const width of [1366, 820, 390, 320]) {
      await p.setViewportSize({ width, height: 820 });
      await reload();
      await p.locator(center + '.pc-loading').waitFor();
      assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await opened();
    }
    console.log('PASS retry, out-of-order pages and desktop/mobile loading');
  } finally {
    await b.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
