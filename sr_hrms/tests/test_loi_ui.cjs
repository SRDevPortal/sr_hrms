// Synthetic local LOI only, email notifications disabled in fixture template.
const {chromium}=require('playwright'),fs=require('fs'),assert=require('assert');
(async()=>{
 const f=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));assert(f.synthetic);
 const b=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,args:['--no-sandbox']});
 const checks=[],errors=[];
 try{
  async function tab(role,viewport){const c=await b.newContext({viewport});await c.addCookies([{name:'sid',value:f.sessions[role],url:'http://localhost:8022'}]);const p=await c.newPage();p.on('pageerror',e=>errors.push(e.message));return p;}
  const hr=await tab('hr',{width:1500,height:1000});
  await hr.goto('http://localhost:8022/app/appointment-letters?letter='+f.draft);
  await hr.frameLocator('.al-frame').getByRole('heading',{name:'Letter of Intent',exact:true}).waitFor();
  assert.equal(await hr.frameLocator('.al-frame').locator('.document-list li').count(),10);
  await hr.frameLocator('.al-frame').getByText('10) Company Guidelines',{exact:true}).waitFor();checks.push('LOI title, all ten documents and final policy section');
  await hr.locator('[data-action="edit"]').click();const modal=hr.locator('.modal:visible');
  await modal.locator('input[data-fieldname="salary"]').waitFor({state:'hidden'});
  await modal.locator('input[data-fieldname="annual_ctc"]').fill('INR 360000');
  await modal.locator('input[data-fieldname="monthly_ctc"]').fill('INR 30000');
  await modal.frameLocator('iframe').getByText('Your Cost to Company (CTC) will be INR 360000 per annum (INR 30000 per month CTC).',{exact:false}).waitFor();
  await hr.screenshot({path:process.argv[3]+'/loi-editor-ui.png',fullPage:true});
  await modal.locator('.modal-footer .btn-primary').click();await hr.locator('.modal:visible').waitFor({state:'hidden'});checks.push('Editable annual/monthly CTC and live preview');
  await hr.locator('[data-action="submit"]').click();await hr.locator('[data-action="approve"]').click();
  const sign=hr.locator('.modal:visible');await sign.getByText('Approve and issue Letter of Intent',{exact:true}).waitFor();
  await sign.locator('input[data-fieldname="signature"]').fill('Test HR');await sign.locator('input[data-fieldname="consent"]').check();
  await sign.locator('.modal-footer .btn-primary').click();await hr.locator('.modal:visible').waitFor({state:'hidden'});checks.push('LOI-specific approval and consent');
  const employee=await tab('employee',{width:390,height:844});
  await employee.goto('http://localhost:8022/app/appointment-letters?letter='+f.draft);await employee.locator('[data-action="acknowledge"]').click();
  await employee.locator('.modal:visible').getByText('Acknowledge Letter of Intent',{exact:true}).waitFor();
  await employee.locator('.modal:visible input[data-fieldname="signature"]').fill('Test Candidate');await employee.locator('.modal:visible input[data-fieldname="consent"]').check();
  await employee.locator('.modal:visible .modal-footer .btn-primary').click();await employee.locator('.modal:visible').waitFor({state:'hidden'});checks.push('Employee LOI acknowledgement on mobile');
  await employee.locator('[data-action="pdf"]').click();await employee.locator('.al-page-count').filter({hasText:'Page 1 of 2'}).waitFor();
  await employee.locator('[data-action="pdf-next"]').click();await employee.locator('.al-page-count').filter({hasText:'Page 2 of 2'}).waitFor();
  assert(await employee.locator('.al-workspace').evaluate(el=>el.scrollWidth<=el.clientWidth+1));checks.push('Two-page signed PDF viewer and mobile width');
  assert.deepEqual(errors,[]);fs.writeFileSync(process.argv[3]+'/loi-ui-results.json',JSON.stringify({checks,errors},null,2));console.log(JSON.stringify({checks,errors}));
 }finally{await b.close();}
})().catch(e=>{console.error(e);process.exit(1)});
