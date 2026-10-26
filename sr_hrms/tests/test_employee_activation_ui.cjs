// Local synthetic fixture only. The real endpoint is tested with missing employment details;
// successful email transport is mocked in the backend tests, never sent from this UI test.
const {chromium}=require('playwright');
const fs=require('fs');const assert=require('assert');
(async()=>{
 const f=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
 assert(f.synthetic && f.email.endsWith('@example.invalid'));
 const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,args:['--no-sandbox']});
 try{
  const ctx=await browser.newContext({viewport:{width:1440,height:1000}});
  await ctx.addCookies([{name:'sid',value:f.sid,url:'http://localhost:8022'}]);
  const page=await ctx.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto('http://localhost:8022/app/employee/'+f.employee);
  try { await page.getByText(/Login invitation: Not Sent/).waitFor(); }
  catch(e){console.log((await page.locator('body').innerText()).slice(-7000));console.log('JS errors',errors);throw e;}
  await page.getByRole('button',{name:'Actions',exact:true}).click();
  await page.getByText('Activate & Send Login Invite',{exact:true}).click();
  const modal=page.locator('.modal:visible');
  await modal.locator('input[data-fieldname="email"]').waitFor();
  assert.equal(await modal.locator('input[data-fieldname="email"]').inputValue(),f.email);
  await page.screenshot({path:process.argv[3]+'/activation-dialog.png'});
  const response=page.waitForResponse(r=>r.url().endsWith('employee_activation.activate'));
  await modal.locator('.modal-footer .btn-primary').click();
  assert(!(await response).ok());
  await page.getByText(/Complete employee details before activation: department/).waitFor();
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({button:true,emailDefault:true,missingDepartmentBlocked:true,errors}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
