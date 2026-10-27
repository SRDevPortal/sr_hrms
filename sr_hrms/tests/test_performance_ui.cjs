// Requires isolated synthetic fixtures. Authenticated requests stay on localhost.
const {chromium}=require('playwright');
const fs=require('fs');const assert=require('assert');
(async()=>{
 const f=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));assert(f.synthetic);
 const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,args:['--no-sandbox']});
 const errors=[],checks=[];
 try{
  async function tab(role){const ctx=await browser.newContext({viewport:{width:1440,height:1000}});await ctx.addCookies([{name:'sid',value:f.sessions[role],url:'http://localhost:8022'}]);const page=await ctx.newPage();page.on('pageerror',e=>errors.push(e.message));return page;}
  const hr=await tab('hr'),employee=await tab('employee');
  const title='UI TEST Warning '+Date.now();
  const modal=p=>p.locator('.modal:visible');
  const fill=async(p,key,value)=>{await modal(p).locator(`[data-fieldname="${key}"] input, input[data-fieldname="${key}"], textarea[data-fieldname="${key}"]`).first().fill(value);};
  const primary=async p=>{await modal(p).locator('.modal-footer .btn-primary').click();await p.locator('.modal:visible').waitFor({state:'hidden'});};
  const action=async(p,key,values={})=>{await p.locator(`[data-action="${key}"]`).click();for(const [k,v] of Object.entries(values))await fill(p,k,v);await primary(p);};
  await hr.goto('http://localhost:8022/app/warnings-pip');
  try{await hr.locator('[data-action="new-warning"]').click();}catch(e){console.log('URL',hr.url(),'Errors',errors,(await hr.locator('body').innerText()).slice(0,4500));throw e;}
  await fill(hr,'employee',f.employee);await modal(hr).locator('input[data-fieldname="title"]').click();
  await fill(hr,'title',title);await fill(hr,'reason','Repeated missed delivery dates');await fill(hr,'internal_notes','UI CONFIDENTIAL HR NOTE');
  await primary(hr);await hr.getByRole('heading',{name:title,exact:true}).waitFor();checks.push('HR creates warning draft');
  await action(hr,'issue');await hr.locator('.pc-detail-meta .pc-badge').filter({hasText:'Issued'}).waitFor();
  // Read the synthetic record ID from the already loaded UI API response through a list call.
  const rows=await hr.evaluate(async()=>{const r=await frappe.call({method:'sr_hrms.services.performance.overview'});return r.message.rows;});
  const warning=rows.find(r=>r.title===title&&r.employee===f.employee);assert(warning);
  await employee.goto('http://localhost:8022/app/warnings-pip?case='+warning.name);
  await employee.locator('[data-action="acknowledge"]').waitFor();
  assert(!(await employee.locator('.performance-workspace').innerText()).includes('UI CONFIDENTIAL HR NOTE'));
  assert.equal(await employee.locator('[data-action="close"]').count(),0);
  await action(employee,'acknowledge');await employee.locator('.pc-detail-meta .pc-badge').filter({hasText:'Acknowledged'}).waitFor();
  await action(employee,'respond',{note:'I received this and would like to discuss the timeline.'});checks.push('Employee acknowledges and responds; HR notes/actions hidden');
  await hr.locator('[data-action="reload"]').click();await hr.getByText('I received this and would like to discuss the timeline.',{exact:true}).waitFor();
  await action(hr,'close',{note:'Concern discussed and improvement verified'});await hr.locator('.pc-detail-meta .pc-badge').filter({hasText:'Closed'}).waitFor();checks.push('HR reviews response and closes warning');
  await hr.goto('http://localhost:8022/app/warnings-pip?case='+f.plan);
  await action(hr,'submit');await hr.locator('.pc-detail-meta .pc-badge').filter({hasText:'Pending Approval'}).waitFor();
  await action(hr,'approve');await hr.locator('.pc-detail-meta .pc-badge').filter({hasText:'Active'}).waitFor();checks.push('PIP submitted and approved');
  await employee.goto('http://localhost:8022/app/warnings-pip?case='+f.plan);
  await action(employee,'acknowledge');
  await hr.locator('[data-action="reload"]').click();await hr.locator('[data-action="review"]').click();
  await fill(hr,'note','All weekly tasks completed on time');
  await modal(hr).locator('select[data-fieldname="status_1"]').selectOption('Achieved');
  await fill(hr,'evidence_1','20 out of 20 tasks completed by deadline');await primary(hr);
  await hr.getByText('All weekly tasks completed on time',{exact:true}).first().waitFor();
  await action(hr,'complete',{note:'Targets verified in final review'});await hr.locator('.pc-detail-meta .pc-badge').filter({hasText:'Completed'}).waitFor();checks.push('Goal review and successful PIP closure');
  await hr.screenshot({path:process.argv[3]+'/performance-desktop.png',fullPage:true});
  await employee.reload();await employee.locator('.pc-detail-meta .pc-badge').filter({hasText:'Completed'}).waitFor();
  await employee.setViewportSize({width:390,height:844});
  assert(await employee.locator('.performance-workspace').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  await employee.screenshot({path:process.argv[3]+'/performance-mobile.png',fullPage:true});checks.push('Employee mobile detail fits viewport');
  assert.deepEqual(errors,[]);fs.writeFileSync(process.argv[3]+'/performance-ui-results.json',JSON.stringify({checks,errors},null,2));console.log(JSON.stringify({checks,errors}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
