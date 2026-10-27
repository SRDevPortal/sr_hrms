// Only synthetic employees and equipment. Outgoing handover mail disabled.
const {chromium}=require('playwright'),fs=require('fs'),assert=require('assert');
(async()=>{
 const f=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));assert(f.synthetic);
 const out=process.argv[3];fs.mkdirSync(out,{recursive:true});const checks=[],errors=[];
 const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,args:['--no-sandbox']});
 try{
  async function tab(role,viewport){const ctx=await browser.newContext({viewport});await ctx.addCookies([{name:'sid',value:f.sessions[role],url:'http://localhost:8022'}]);const p=await ctx.newPage();p.on('pageerror',e=>{errors.push(e.message);console.log('PAGE ERROR',e.message);});p.on('response',r=>{if(r.url().includes('sr_hrms.services.assets'))console.log('API',r.status(),r.url().split('.').pop());});await p.goto('http://localhost:8022/app/asset-management');await p.locator('.am-stats').waitFor();return p;}
  async function submit(p){await p.locator('.modal:visible .modal-footer .btn-primary').click();await p.locator('.modal:visible').waitFor({state:'hidden'});}
  async function openAsset(p){await p.locator('.am-search').fill(f.prefix);await p.locator('[data-open="'+f.asset+'"]').click();await p.locator('.am-custody').waitFor();}
  const hr=await tab('hr',{width:1500,height:1000});await hr.waitForFunction(()=>getComputedStyle(document.querySelector('.am-stats')).display==='grid');
  await hr.screenshot({path:out+'/asset-register.png',fullPage:true});checks.push('HR register and summary');
  await hr.locator('.am-filter').selectOption('Retired');await hr.getByText('No matching assets').waitFor();await hr.locator('.am-filter').selectOption('');
  await openAsset(hr);await hr.locator('[data-action="assign"]').click();
  let modal=hr.locator('.modal:visible');await modal.locator('input[data-fieldname="employee"]').fill(f.employee);await modal.locator('input[data-fieldname="employee"]').press('Tab');await submit(hr);
  await hr.locator('.am-custody .am-pending').waitFor();assert.equal(await hr.locator('[data-action="assign"]').count(),0);checks.push('Assignment immediately reserves asset');
  await hr.screenshot({path:out+'/asset-handover.png',fullPage:true});
  const employee=await tab('employee',{width:390,height:844});await openAsset(employee);
  assert.equal(await employee.locator('[data-action="return"]').count(),0);
  assert(await employee.locator('.am-workspace').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  await employee.screenshot({path:out+'/asset-employee-mobile.png',fullPage:true});checks.push('Employee mobile and restricted actions');
  await employee.locator('[data-action="mismatch"]').click();await employee.locator('.modal:visible textarea[data-fieldname="note"]').fill('Synthetic: charger missing');await submit(employee);
  await employee.locator('.am-issue').waitFor();
  await hr.reload();await hr.locator('.am-stats').waitFor();await openAsset(hr);
  await hr.locator('[data-action="resolve"]').click();await hr.locator('.modal:visible textarea[data-fieldname="note"]').fill('Synthetic: charger provided');await submit(hr);
  await employee.reload();await employee.locator('.am-stats').waitFor();await openAsset(employee);
  await employee.locator('[data-action="acknowledge"]').click();await employee.locator('.modal:visible input[data-fieldname="consent"]').check();await submit(employee);
  await employee.locator('.am-acknowledged').waitFor();checks.push('Mismatch, HR resolution and employee acknowledgement');
  const other=await tab('other',{width:1200,height:900});await other.getByText('No assets assigned yet').waitFor();checks.push('Other employee cannot see custody');
  await hr.reload();await hr.locator('.am-stats').waitFor();await openAsset(hr);
  await hr.locator('[data-action="return"]').click();modal=hr.locator('.modal:visible');await modal.locator('select[data-fieldname="condition"]').selectOption('Damaged');await modal.locator('textarea[data-fieldname="note"]').fill('Synthetic screen damage');await submit(hr);
  await hr.locator('[data-action="repair_complete"]').waitFor();checks.push('Damaged return routes to maintenance');
  await hr.locator('[data-action="repair_complete"]').click();await hr.locator('.modal:visible select[data-fieldname="condition"]').selectOption('Good');await hr.locator('.modal:visible textarea[data-fieldname="note"]').fill('Synthetic repair complete; accessories verified');await submit(hr);
  await hr.locator('[data-action="assign"]').waitFor();await hr.screenshot({path:out+'/asset-history.png',fullPage:true});checks.push('Repair release and custody history');
  await hr.locator('[data-action="home"]').click();await hr.locator('[data-action="settings"]').click();await hr.locator('.modal:visible .grid-body').waitFor();await hr.screenshot({path:out+'/asset-settings.png',fullPage:true});await submit(hr);checks.push('Configurable category and handover settings');
  await hr.locator('[data-action="new"]').click();modal=hr.locator('.modal:visible');await modal.locator('input[data-fieldname="tag"]').fill(f.prefix+'-02');await modal.locator('input[data-fieldname="title"]').fill('Synthetic UI phone');await modal.locator('select[data-fieldname="category"]').selectOption('Laptop');await modal.locator('select[data-fieldname="category"]').selectOption('Phone');assert.equal(await modal.locator('textarea[data-fieldname="accessories"]').inputValue(),'Charger');await modal.locator('input[data-fieldname="location"]').fill('Synthetic IT store');await modal.locator('.am-photo-input').setInputFiles({name:'synthetic.png',mimeType:'image/png',buffer:fs.readFileSync(require('path').join(require('path').dirname(process.argv[2]),'asset-test-photo.png'))});await modal.locator('.am-photo-status').filter({hasText:'ready to save'}).waitFor();await submit(hr);await hr.getByRole('heading',{name:'Synthetic UI phone',exact:true}).waitFor();checks.push('Register asset through UI');await hr.locator('[data-action="photo"]').click();await hr.locator('.modal:visible img').waitFor();assert.equal(await hr.locator('.modal:visible img').count(),1);await submit(hr);checks.push('Photo upload and inline preview');
  assert.deepEqual(errors,[]);fs.writeFileSync(out+'/results.json',JSON.stringify({checks,errors},null,2));console.log(JSON.stringify({checks,errors}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
