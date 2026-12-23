// Component check. Set V2_JQUERY to the local bench copy of jquery.min.js.
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({executablePath:process.env.V2_QA_CHROMIUM || undefined});
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(4000);
    await page.addScriptTag({path:process.env.V2_JQUERY});
    await page.addScriptTag({path:path.join(__dirname,'../public/js/appointment_offer.js')});
    await page.evaluate(() => {
      window.frappe = {confirm:(_,yes)=>yes(), throw:m=>{throw new Error(m);}};
      const data = {employee:'Test',joining_date:'2026-12-01',template:'T'};
      const fields = {};
      for (const key of ['offer_panel','include_salary','salary_rows','salary_notes','salary_currency',
        'salary_preset','load_salary_preset','salary_summary','monthly_ctc','annual_ctc','salary']) {
        fields[key] = {$wrapper:$('<div>').appendTo(document.body)};
      }
      const dialog = {fields_dict:fields,$wrapper:$(document.body),get_value:k=>data[k],
        set_df_property:()=>{},set_value:(k,v)=>{data[k]=v;}};
      const assignment = {salary_structure:'Assigned',allow_import:true};
      const money = n => ({monthly:n.toFixed(2),annual:(12*n).toFixed(2)});
      const salary = {currency:'INR',rows:[],totals:{net:money(25420),ctc:money(31000),gross:money(31000),
        employer:money(2790),deductions:money(5580)}};
      const inputs = {source:'assignment',structure:'Assigned',amount:'372000',basis:'Annual',pf:'',esi:''};
      const api = async (method,args) => {
        if (method==='offer_assignment') return assignment;
        if (args.options.source !== 'assignment') throw new Error('Wrong source');
        return {salary,record:{inputs},assignment};
      };
      window.offer = appointmentOffer(dialog,null,[{name:'Assigned',structure_name:'Assigned',currency:'INR'}],
        api,()=>{},()=>{},'QA');
      offer.template({name:'T',offer_structure:'Assigned',letter_kind:'Appointment Letter'});
    });
    await page.locator('[data-load]').click();
    await page.getByText('Import exact salary breakdown').click();
    await page.getByText('Use these amounts').click();
    await page.locator('.ac-applied').waitFor();
    const saved = await page.evaluate(()=>offer.payload());
    assert.equal(saved.offer.inputs.source,'assignment');
    assert.equal(saved.monthly_ctc,'INR 31000.00');
    assert.equal(saved.salary_breakup.totals.net.monthly,'25420.00');
    await page.locator('[name=amount]').fill('1000');
    await assert.rejects(page.evaluate(()=>offer.payload()), /review and accept/);
    console.log('Assignment preview, acceptance and stale edit checks passed');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
