// Browser UI contract against synthetic responses. Backend tests use actual Frappe records.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const read = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.V2_QA_CHROMIUM || undefined,
    args: ['--disable-gpu'],
  });
  try {
    for (const width of [390, 1360]) {
      const page = await browser.newPage({viewport:{width,height:900}});
      page.setDefaultTimeout(4500);
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      const app = {candidate_name:'Test Applicant', email:'test@example.invalid', name:'QA',
        status:'Draft', details:{}, genders:[], documents:[], required_fields:[], revision:1,
        agreements:['Joining Kit','NDA','Undertaking'].map((title,i) => ({digest:'digest'+i,
          text:{title,version_label:'1', company:'Test',candidate:'Test Applicant',
            body:'Review carefully <img src=x onerror=alert(1)>',consent:'I accept'}}))};
      await page.route('**/*', route => {
        const url = new URL(route.request().url());
        if (url.pathname === '/join') return route.fulfill({contentType:'text/html',body:read('www/join.html')});
        if (url.pathname.endsWith('.js')) return route.fulfill({contentType:'text/javascript',body:read('public/js/joining_portal.js')});
        if (url.pathname.endsWith('.css')) return route.fulfill({contentType:'text/css',body:read('public/css/joining.css')});
        if (url.pathname.endsWith('sign_agreement')) {
          const v = route.request().postDataJSON();
          assert.equal(v.consent,1);
          assert.equal(v.revision,app.revision++);
          const signed = app.agreements.find(a=>a.digest===v.digest);
          signed.signed={name:v.typed_name,at:'2026-12-18'};
          signed.receipt='<strong>Signed by Test Applicant</strong>';
        }
        return route.fulfill({json:{message:app}});
      });
      await page.addInitScript(()=>sessionStorage.setItem('sr_hrms.joining.session','qa'));
      await page.goto('http://qa.localhost/join#test');
      await page.locator('[data-step="4"]').click();
      for (let i=0;i<3;i++) {
        const card = page.locator('[data-agreement="'+i+'"]');
        await card.locator('input[type=checkbox]').check();
        await card.locator('input[type=text]').fill('Test Applicant');
        await card.locator('[data-sign]').click();
        await card.locator('[data-receipt]').waitFor();
      }
      assert.equal(await page.locator('[data-agreement] img').count(),0);
      assert.equal(await page.locator('[data-sign]').count(),0);
      const download = page.waitForEvent('download');
      await page.locator('[data-receipt]').first().click();
      assert.match(fs.readFileSync(await (await download).path(),'utf8'), /Signed by Test Applicant/);
      assert.deepEqual(errors,[]);
      console.log(width,'three signatures and receipt passed');
      await page.close();
    }
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
