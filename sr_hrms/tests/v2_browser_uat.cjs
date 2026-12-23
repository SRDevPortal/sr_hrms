// Opt-in only. This creates two attendance rows and a letter on a disposable local site.
// Provide a synthetic fixture with employee, employee2, day, opt.structure and the
// local Administrator secret. See V2-UAT.md for fixture requirements.
const assert = require('node:assert/strict');

async function run() {
  const { chromium } = require('playwright');
  const meta = JSON.parse(require('node:fs').readFileSync(process.env.V2_QA_FIXTURE, 'utf8'));
  const base = 'http://127.0.0.1:18442';
  const options = process.env.V2_QA_CHROMIUM
    ? { executablePath: process.env.V2_QA_CHROMIUM, args: ['--disable-gpu'] }
    : {};
  const browser = await chromium.launch(options);
  try {
    const p = await browser.newPage({ locale: 'en-US', viewport: { width: 1500, height: 1000 } });
    const auth = await p.request.post(base + '/api/method/login', {
      form: { usr: 'Administrator', pwd: meta.secret },
    });
    assert(auth.ok());
    const pause = () => p.waitForTimeout(1100);
    const go = async (route) => {
      await p.goto(base + '/app/' + route, { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.frappe?.boot?.user);
    };
    await go('mark-attendance');
    await p.locator('.ma-page').waitFor();
    await pause();
    await p.getByText('Date range', { exact: true }).first().click();
    await p.waitForURL('**/app/attendance-range');
    const range = p.locator('.ar-workspace');
    const checkStep = async (name) => {
      assert.equal(await range.locator('[data-view]:visible').count(), 1);
      assert.equal(await range.locator('[data-view]:visible').getAttribute('data-view'), name);
    };
    await range.locator('[data-view="setup"]').waitFor();
    await checkStep('setup');
    // Simulate a browser that cached the single-day dialog under its original URL.
    await p.route('**/js/range_attendance.js?v=*', (route) =>
      route.fulfill({
        contentType: 'application/javascript',
        body: 'window.openAttendanceRange = () => {};',
      }),
    );
    await p.reload();
    await range.locator('[data-cell]').first().waitFor();
    await checkStep('setup');
    await p.route('**/js/range_attendance.js?page=*', (route) => route.abort(), { times: 1 });
    await p.reload();
    await range.getByRole('button', { name: 'Retry' }).click();
    await range.locator('[data-cell]').first().waitFor();
    await checkStep('setup');
    console.log('PASS Direct attendance page, cached dialog and failed asset recovery');
    const calendarDays = range.locator('[data-column]');
    const current = await range.locator('[name=month]').inputValue();
    const [year, month] = current.split('-').map(Number);
    assert.equal(await calendarDays.count(), new Date(Date.UTC(year, month, 0)).getUTCDate());
    const employeeRow = range.locator('[data-employee="' + meta.employee2 + '"]');
    const cells = employeeRow.locator('[data-cell]');
    await cells.first().click();
    assert.equal(await employeeRow.locator('[data-cell][aria-pressed=true]').count(), 1);
    if ((await cells.count()) >= 3) {
      await cells.nth(2).click();
      assert.equal(await employeeRow.locator('[data-cell][aria-pressed=true]').count(), 2);
      assert.equal(await cells.nth(1).getAttribute('aria-pressed'), 'false');
    }
    await range.locator('[data-shift="-1"]').click();
    await range.locator('[data-column]').first().waitFor();
    assert.equal(await range.locator('[data-cell][aria-pressed=true]').count(), 0);
    await range.locator('[data-mode=range]').click();
    const field = (k) => range.locator('[name="' + k + '"]').first();
    const start = new Date(meta.day);
    start.setUTCDate(start.getUTCDate() - 2);
    await field('from_date').fill(start.toISOString().slice(0, 10));
    await field('to_date').fill(meta.day);
    await p.locator('[data-person="' + meta.employee2 + '"]').waitFor();
    await range.locator('input[type=search]').fill(meta.employee2);
    await p.locator('[data-all]').first().check();
    await field('manual_in').fill('09:00');
    await field('manual_out').fill('18:00');
    await field('reason').fill('QA missing attendance register');
    await p.locator('[data-preview]').click();
    await range.locator('[data-totals]').filter({ hasText: 'Ready 3' }).waitFor();
    await checkStep('review');
    await field('exclude').check();
    assert(await p.locator('[data-save]').isDisabled());
    await p.locator('[data-preview]').click();
    await range.locator('[data-totals]').filter({ hasText: 'Ready 2' }).waitFor();
    await p.locator('[data-save]').click();
    await range.locator('[data-saved]').filter({ hasText: '2 saved' }).waitFor();
    await checkStep('done');
    console.log('PASS Date range filter, preview, exclusion, re-review and save');

    await go('appointment-letters');
    await p.locator('[data-action="new"]').click();
    const modal = p.locator('.al-compose:visible');
    await modal.getByText('Template preview', { exact: false }).waitFor();
    assert.ok(await modal.locator('[data-save-draft]').isDisabled());
    await modal.locator('.al-employee-search').fill(meta.employee);
    await modal.locator('.al-employee-results button').first().click();
    await pause();
    const f = (k) => modal.locator('[name="' + k + '"]');
    assert.equal(await modal.locator('[data-mode="Automatic"]').getAttribute('aria-pressed'), 'true');
    assert.equal(await f('structure').inputValue(), meta.opt.structure);
    await f('basis').selectOption('Annual');
    const split = (await modal.locator('[data-basis]').innerText()).includes('split the full CTC');
    const net = split ? '22,140.00' : '18,050.00';
    await f('amount').fill(split ? '324000' : '269400');
    await f('pf').selectOption('Company rule');
    await f('esi').selectOption('Yes');
    await modal.locator('[data-calc]').click();
    await modal.locator('.ac-totals').getByText(net).waitFor();
    const viewer = modal.locator('dialog.ac-preview');
    const salaryTab = viewer.locator('[data-part=salary]');
    await viewer.frameLocator('iframe').getByText(net, { exact: true }).first().waitFor();
    assert.equal(await salaryTab.getAttribute('aria-pressed'), 'true');
    await modal.locator('[data-open-preview]').click();
    await viewer.locator('[data-part=letter]').click();
    await viewer.frameLocator('iframe').locator('.sheet:not(.salary-annexure)').first().waitFor();
    await salaryTab.click();
    await viewer.frameLocator('iframe').getByText(net, { exact: true }).first().waitFor();
    await viewer.locator('[data-expand]').click();
    console.log('PASS Salary preview');
    await modal.getByText('Use these amounts').click();
    await p.locator('.modal:visible .btn-primary').filter({ hasText: 'Yes' }).last().click();
    await pause();
    await p.waitForFunction(
      (amount) => document.querySelector('.al-compose iframe')?.srcdoc.includes(amount),
      net,
    );
    await modal.locator('[data-save-draft]').click();
    await modal.waitFor({ state: 'hidden' });
    await p.locator('[data-action="edit"]').waitFor();
    console.log('PASS Draft saved');
    await p.locator('[data-action="edit"]').click();
    await modal.waitFor();
    await pause();
    assert.equal(await modal.locator('[data-mode="Automatic"]').getAttribute('aria-pressed'), 'true');
    assert.equal(await modal.locator('.al-offer-grid:visible').count(), 0);
    await modal.locator('[data-mode="Manual"]').click();
    await p.locator('.modal:visible button').filter({ hasText: /^No$/ }).last().click();
    await pause();
    assert.equal(await modal.locator('[data-mode="Automatic"]').getAttribute('aria-pressed'), 'true');
    await modal.locator('[data-mode="Manual"]').click();
    await p.locator('.modal:visible button').filter({ hasText: /^Yes$/ }).last().click();
    await pause();
    assert.equal(await modal.locator('[data-mode="Manual"]').getAttribute('aria-pressed'), 'true');
    assert.equal(await modal.locator('.al-offer-grid:visible').count(), 1);
    await modal.locator('[data-reason] input').fill('Custom compensation negotiated');
    await modal.locator('[data-save-draft]').click();
    await modal.waitFor({ state: 'hidden' });
    await p.getByText('Manual salary override').waitFor();
    console.log('PASS reopen, cancel, switch to manual, retain rows and audit reason');
  } finally {
    await browser.close();
  }
}
if (process.env.V2_QA_FIXTURE)
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
else console.log('V2 browser UAT requires an isolated V2_QA_FIXTURE.');
