// Synthetic local records only; template email notifications are disabled.
const {chromium}=require('playwright'),fs=require('fs'),assert=require('assert');
(async()=>{
 const f=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));assert(f.synthetic);
 const out=process.argv[3],checks=[],errors=[];
 const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,args:['--no-sandbox']});
 try{
  async function tab(role,viewport){const ctx=await browser.newContext({viewport});await ctx.addCookies([{name:'sid',value:f.sessions[role],url:'http://localhost:8022'}]);const p=await ctx.newPage();p.on('pageerror',e=>errors.push(e.message));return p;}
  const hr=await tab('hr',{width:1500,height:1050});
  await hr.goto('http://localhost:8022/app/appointment-letters');await hr.locator('.al-stats').waitFor();
  await hr.waitForFunction(()=>getComputedStyle(document.querySelector('.al-stats')).display==='grid');
  await hr.locator('.al-search').fill(f.employee);assert.equal(await hr.locator('.al-register tbody tr').count(),2);
  await hr.screenshot({path:out+'/appointments-dashboard.png',fullPage:true});checks.push('HR register, search and summary');
  await hr.locator('.al-filter').selectOption('Completed');await hr.getByText('No letters to show',{exact:true}).waitFor();checks.push('Filter empty state');
  await hr.goto('http://localhost:8022/app/appointment-letters?letter='+f.draft);await hr.locator('[data-action="edit"]').waitFor();
  await hr.frameLocator('.al-frame').getByText('Compensation: INR 50,000 per month',{exact:false}).waitFor();
  await hr.screenshot({path:out+'/appointments-preview.png',fullPage:true});checks.push('Embedded letter preview and workflow actions');
  await hr.locator('[data-action="edit"]').click();const modal=hr.locator('.modal:visible');
  await modal.frameLocator('iframe').getByText('INR 50,000 per month',{exact:false}).waitFor();
  await modal.locator('input[data-fieldname="salary"]').fill('INR 60,000 per month');
  await modal.frameLocator('iframe').getByText('INR 60,000 per month',{exact:false}).waitFor();
  await hr.screenshot({path:out+'/appointments-editor.png',fullPage:true});checks.push('Live editor preview updates unsaved compensation');
  await modal.locator('.modal-footer .btn-primary').click();await hr.locator('.modal:visible').waitFor({state:'hidden'});
  await hr.frameLocator('.al-frame').getByText('INR 60,000 per month',{exact:false}).waitFor();
  await hr.locator('[data-action="submit"]').click();await hr.locator('[data-action="approve"]').waitFor();
  await hr.locator('[data-action="approve"]').click();const sign=hr.locator('.modal:visible');
  await sign.locator('input[data-fieldname="signature"]').fill('Synthetic HR Reviewer');await sign.locator('input[data-fieldname="consent"]').check();
  await sign.locator('.modal-footer .btn-primary').click();await hr.locator('.modal:visible').waitFor({state:'hidden'});
  await hr.locator('.al-intro .al-badge').filter({hasText:'Awaiting Employee'}).waitFor();checks.push('HR save, submit, approve and issue');
  await hr.goto('http://localhost:8022/app/appointment-letters');await hr.locator('[data-action="templates"]').click();
  await hr.locator('[data-template="'+f.template+'"]').click();await hr.locator('.modal:visible input[data-fieldname="signatory_title"]').waitFor();
  await hr.screenshot({path:out+'/appointments-template.png',fullPage:true});checks.push('Template branding, wording and signatory configuration');
  const employee=await tab('employee',{width:390,height:844});
  await employee.goto('http://localhost:8022/app/appointment-letters?letter='+f.draft);await employee.locator('[data-action="acknowledge"]').waitFor();
  assert.equal(await employee.locator('[data-action="edit"]').count(),0);
  assert(await employee.locator('.al-workspace').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  await employee.screenshot({path:out+'/appointments-employee-mobile.png',fullPage:true});checks.push('Employee mobile layout and role-specific actions');
  await employee.locator('[data-action="acknowledge"]').click();const accept=employee.locator('.modal:visible');
  await accept.locator('input[data-fieldname="signature"]').fill('Synthetic Employee');await accept.locator('input[data-fieldname="consent"]').check();
  await accept.locator('.modal-footer .btn-primary').click();await employee.locator('.modal:visible').waitFor({state:'hidden'});
  await employee.locator('.al-intro .al-badge').filter({hasText:'Completed'}).waitFor();
  await employee.frameLocator('.al-frame').getByText('Employee acknowledgement',{exact:true}).waitFor();checks.push('Employee consent and completed signed preview');
  const pdf=await employee.request.get('http://localhost:8022/api/method/sr_hrms.services.appointments.pdf?name='+f.draft);assert.equal(pdf.status(),200);assert((await pdf.body()).subarray(0,4).toString()==='%PDF');checks.push('Authenticated PDF output');
  await employee.locator('[data-action="pdf"]').click();await employee.locator('.al-page-count').filter({hasText:'Page 1 of'}).waitFor();
  assert(await employee.locator('.al-pdf canvas').evaluate(c=>c.width>0&&c.height>0));checks.push('Mobile PDF rendered in embedded canvas viewer');
  const longLetter=await hr.evaluate(async f=>{
    const api=async(method,args)=>(await frappe.call({method:'sr_hrms.services.appointments.'+method,args})).message;
    const t=await api('get_template',{name:f.template});t.body+='\n\n'+Array.from({length:40},(_,i)=>`Section ${i+1}: Synthetic policy wording. Employees and managers will review their commitments and responsibilities together. This paragraph is only test data for checking document pagination.`).join('\n\n');
    await api('save_template',{name:t.name,revision:t.revision,values:t});
    return api('save_draft',{employee:f.employee,template:f.template,values:{salary:'Test salary',probation:'Test period',notice_period:'Test notice',work_location:'Test location'}});
  },f);
  await hr.goto('http://localhost:8022/app/appointment-letters?letter='+longLetter.name);await hr.locator('[data-action="pdf"]').click();await hr.locator('.al-page-count').filter({hasText:'Page 1 of'}).waitFor();
  const pages=Number((await hr.locator('.al-page-count').innerText()).split(' of ')[1]);assert(pages>1);
  await hr.locator('[data-action="pdf-next"]').click();await hr.locator('.al-page-count').filter({hasText:'Page 2 of'}).waitFor();
  await hr.locator('.al-pdf-zoom').selectOption('1.5');await hr.locator('[data-action="pdf-prev"]').click();await hr.locator('.al-page-count').filter({hasText:'Page 1 of'}).waitFor();checks.push('Multipage PDF navigation and zoom');
  const other=await tab('other',{width:1300,height:900});await other.goto('http://localhost:8022/app/appointment-letters');await other.locator('.al-empty').waitFor();
  const denied=await other.request.get('http://localhost:8022/api/method/sr_hrms.services.appointments.preview?name='+f.draft);assert.equal(denied.status(),403);checks.push('Other employee cannot preview letter');
  assert.deepEqual(errors,[]);fs.writeFileSync(out+'/appointments-ui-results.json',JSON.stringify({checks,errors},null,2));console.log(JSON.stringify({checks,errors}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
