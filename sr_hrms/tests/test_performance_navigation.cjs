const {chromium}=require('playwright');const fs=require('fs');const assert=require('assert');
(async()=>{
 const f=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
 const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,args:['--no-sandbox']});
 try{
 const ctx=await browser.newContext({viewport:{width:1440,height:1000}});await ctx.addCookies([{name:'sid',value:f.sessions.hr,url:'http://localhost:8022'}]);
 const page=await ctx.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://localhost:8022/app/warnings-pip');
 await page.locator('.bp-sidebar a[href="/app/warnings-pip"]').waitFor();
 await page.locator('[data-action="new-pip"]').click();const modal=page.locator('.modal:visible');
 for(const [key,value] of Object.entries({employee:f.employee,title:'UI TEST PIP creation',reason:'Improve delivery',manager:f.users[2],support:'Weekly coaching'})){
  await modal.locator(`input[data-fieldname="${key}"],textarea[data-fieldname="${key}"]`).fill(value);
  await modal.locator('.modal-title').click();
 }
 await modal.locator('.grid-add-row').click();
 await modal.locator('.grid-body .grid-row [data-fieldname="goal"]').first().click();
 await modal.locator('input[data-fieldname="goal"]').fill('Deliver tasks on time');
 await modal.locator('input[data-fieldname="target"]').fill('95% on time for 30 days');
 const saved=page.waitForResponse(r=>r.url().endsWith('performance.save_draft'));
 await modal.locator('.modal-footer .btn-primary').click();const res=await saved;
 if(!res.ok())console.log(await res.text());assert(res.ok());
 await page.getByRole('heading',{name:'UI TEST PIP creation',exact:true}).waitFor();
 await page.screenshot({path:process.argv[3]+'/performance-draft-desktop.png',fullPage:true});
 await page.locator('[data-action="back"]').click();await page.locator('[data-action="settings"]').click();
 await page.locator('input[data-fieldname="default_days"]').waitFor();
 await page.goto('http://localhost:8022/app/employee/'+f.employee);
 await page.getByRole('button',{name:'View',exact:true}).click();
 await page.locator('.dropdown-menu').getByText('Warnings & PIP',{exact:true}).click();
 await page.locator('#pc-search').waitFor();assert.equal(await page.locator('#pc-search').inputValue(),f.employee);
 assert.deepEqual(errors,[]);console.log(JSON.stringify({sidebar:true,pipDraftForm:true,settings:true,employeeShortcut:true,errors}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
