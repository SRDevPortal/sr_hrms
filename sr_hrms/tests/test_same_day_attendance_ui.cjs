// Browser-level interaction test with a synthetic employee and preview-only API.
const {chromium}=require('playwright'),fs=require('fs'),assert=require('assert');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE});
 try{
  const page=await browser.newPage();await page.setContent('<div id="wrapper"></div>');
  await page.addScriptTag({content:fs.readFileSync(process.argv[2],'utf8')});
  await page.evaluate(()=>{
   window.__=v=>v;window.requests=[];
   const employee={employee:'TEST-EMP',employee_name:'Synthetic Employee',employee_code:'TEST',department:'Test',shift:'Day',status:'Not marked',modified:null};
   window.frappe={pages:{'mark-attendance':{}},utils:{escape_html:v=>$('<div>').text(v).html()},datetime:{get_today:()=> '2026-11-02',add_days:(date,n)=>new Date(Date.parse(date)+n*86400000).toISOString().slice(0,10)},breadcrumbs:{add(){}},msgprint:message=>{window.message=message;},show_alert(){},confirm:(text,yes)=>yes(),ui:{
    make_app_page:({parent})=>({main:$(parent),btn_primary:$('<button>'),set_primary_action(){},add_inner_button(){}}),
    Dialog:class{constructor(opts){this.opts=opts;this.fields_dict={preview:{$wrapper:$('<div>')}};window.dialog=this;}show(){}hide(){}get_primary_btn(){return $('<button>');}}
   },call:async({method,args})=>{
    if(method.endsWith('get_rows'))return {message:{rows:[employee],closed:false}};
    requests.push(args);if(args.save)throw Error('This test only previews');
    return {message:{errors:[],preview:args.changes.map(c=>({employee_name:'Synthetic Employee',old:{status:'Not marked'},new:{status:c.status,manual_in:c.manual_in,manual_out:c.manual_out,working_hours:0},reason:c.reason}))}};
   }};
  });
  await page.addScriptTag({content:fs.readFileSync('sr_hrms/page/mark_attendance/mark_attendance.js','utf8')});
  await page.evaluate(()=>frappe.pages['mark-attendance'].on_page_load(document.querySelector('#wrapper')));
  await page.locator('.ma-record-times').waitFor();const row=page.locator('tbody tr');
  assert(await row.locator('.ma-in').isDisabled());assert(await row.locator('.ma-out').isDisabled());
  await row.locator('.ma-in').evaluate(e=>e.value='10:06');await row.locator('.ma-out').evaluate(e=>e.value='19:06');
  await row.locator('.ma-status-choice[data-status="Present"]').click();await row.locator('.ma-reason').fill('HR verified presence');await row.locator('.ma-save-row').click();
  await page.waitForFunction(()=>requests.length===1);let payload=await page.evaluate(()=>requests[0].changes[0]);
  assert.equal(payload.manual_in,'');assert.equal(payload.manual_out,'');assert.equal(payload.break_minutes,0);assert.equal(payload.status,'Present');
  await page.locator('.ma-record-times').check();await row.locator('.ma-save-row').click();
  await page.waitForFunction(()=>requests.length===2);payload=await page.evaluate(()=>requests[1].changes[0]);
  assert.equal(payload.manual_in,'2026-11-02 10:06');assert.equal(payload.manual_out,'2026-11-02 19:06');
  await page.locator('.ma-record-times').uncheck();await row.locator('.ma-status').selectOption('Calculate from times');assert(await page.locator('.ma-record-times').isChecked());
  await row.locator('.ma-status').selectOption('Half Day');await page.locator('.ma-record-times').uncheck();
  await row.locator('.ma-select').check();await page.locator('.ma-bulk-reason').fill('Batch presence verified');
  await page.locator('.ma-bulk-out').evaluate(e=>e.value='23:59');await page.locator('.ma-apply').click();
  await page.waitForFunction(()=>requests.length===3);payload=await page.evaluate(()=>requests[2].changes[0]);assert.equal(payload.manual_out,'');
  console.log('PASS: same-day status-only default, stale future times ignored, explicit actual times, calculate mode, bulk status marking');
 }finally{await browser.close();}
})().catch(e=>{console.error(e.message.split('Call log:')[0]);process.exitCode=1;});
