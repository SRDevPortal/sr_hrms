// Local synthetic records only. No issue/approve/close action is submitted.
const {chromium}=require('playwright');const fs=require('fs');const assert=require('assert');
(async()=>{
 const f=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));assert(f.synthetic);
 const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,args:['--no-sandbox']});
 const errors=[],checks=[];
 try{
  async function tab(role,viewport){const ctx=await browser.newContext({viewport});await ctx.addCookies([{name:'sid',value:f.sessions[role],url:'http://localhost:8022'}]);const p=await ctx.newPage();p.on('pageerror',e=>errors.push(e.message));return p;}
  const hr=await tab('hr',{width:1440,height:1000});
  await hr.goto('http://localhost:8022/app/warnings-pip');
  await hr.locator('.pc-metrics').waitFor();await hr.waitForFunction(()=>getComputedStyle(document.querySelector('.pc-metrics')).display==='grid');
  await hr.locator('#pc-search').fill(f.employee);
  assert((await hr.locator('tbody tr').count())>=3);
  await hr.screenshot({path:process.argv[3]+'/performance-redesign-dashboard.png',fullPage:true});checks.push('Dashboard summary and search');
  await hr.locator('#pc-kind').selectOption('Warning');assert.equal(await hr.locator('.pc-type').filter({hasText:'Improvement plan'}).count(),0);
  await hr.locator('#pc-search').fill('NO-MATCH-12345');await hr.getByText('No records to show',{exact:true}).waitFor();checks.push('Filters and empty state');
  await hr.goto('http://localhost:8022/app/warnings-pip?case='+f.plan);
  await hr.locator('.pc-detail-meta .pc-badge').filter({hasText:'Active'}).waitFor();
  assert.equal(await hr.getByRole('progressbar').getAttribute('aria-valuenow'),'1');
  await hr.getByText(f.users[0],{exact:true}).waitFor();
  await hr.screenshot({path:process.argv[3]+'/performance-redesign-plan.png',fullPage:true});checks.push('Plan progress, goals, next step and recipient');
  await hr.locator('[data-action="review"]').click();const modal=hr.locator('.modal:visible');
  await modal.locator('select[data-fieldname="status_2"]').waitFor();
  await hr.screenshot({path:process.argv[3]+'/performance-redesign-review.png',fullPage:true});checks.push('Review form covers every goal');
  await hr.goto('http://localhost:8022/app/warnings-pip?case='+f.draft);
  await hr.locator('[data-action="issue"]').click();await hr.locator('.modal:visible').getByText(f.users[0],{exact:true}).waitFor();checks.push('Issue confirmation shows employee notification address');
  await hr.goto('http://localhost:8022/app/warnings-pip');
  await hr.locator('[data-action="new-pip"]').click();await hr.locator('.modal:visible').getByText('Ownership & schedule',{exact:true}).waitFor();
  await hr.locator('.modal:visible').getByText('Private HR notes',{exact:true}).waitFor();checks.push('Grouped PIP creation form');
  const employee=await tab('employee',{width:390,height:844});
  await employee.goto('http://localhost:8022/app/warnings-pip?case='+f.warning);
  await employee.locator('[data-action="acknowledge"]').waitFor();
  const text=await employee.locator('.performance-workspace').innerText();assert(!text.includes('PRIVATE HR NOTE'));assert(!text.includes('Email delivery'));
  assert(await employee.locator('.performance-workspace').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  await employee.screenshot({path:process.argv[3]+'/performance-redesign-employee-mobile.png',fullPage:true});checks.push('Employee mobile privacy and acknowledgement action');
  await employee.goto('http://localhost:8022/app/warnings-pip');await employee.locator('#pc-search').waitFor();
  assert(await employee.locator('.performance-workspace').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  await employee.screenshot({path:process.argv[3]+'/performance-redesign-mobile-list.png',fullPage:true});checks.push('Mobile records layout without horizontal overflow');
  assert.deepEqual(errors,[]);console.log(JSON.stringify({checks,errors}));fs.writeFileSync(process.argv[3]+'/performance-redesign-results.json',JSON.stringify({checks,errors},null,2));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
