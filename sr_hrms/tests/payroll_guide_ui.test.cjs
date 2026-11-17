if (!process.env.HRMS_TEST_PASSWORD) throw Error('Set HRMS_TEST_PASSWORD for the test account');
const base=process.env.TARGET_URL || 'http://localhost:8028';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
(async()=>{
 const browser=await chromium.launch({headless:true});const ctx=await browser.newContext({extraHTTPHeaders:{'ngrok-skip-browser-warning':'1'},viewport:{width:1440,height:1050}});
 const response=await ctx.request.post(base+'/api/method/login',{form:{usr:process.env.HRMS_TEST_USER || 'Administrator',pwd:process.env.HRMS_TEST_PASSWORD}});
 if(!response.ok())throw Error('Login failed');
 const page=await ctx.newPage();


 const errors=[];page.on('pageerror',e=>errors.push(e.message));

 let closed=false, generated=0;
 const review=()=>({company:'SRIAAS',start:'2026-10-01',end:'2026-10-31',period:closed?'TEST-PERIOD':null,status:closed?'Closed':'Not started',issues:[],token:'review-token',existing_payroll:[],employees:[{employee:'TEST-EMP',employee_name:'UAT Person',counts:{Present:31},records:31,missing_dates:[],days:[]}]});
 await page.route('**/api/method/sr_hrms.services.payroll_wizard.*',async route=>{
  const method=route.request().url().split('.').pop().split('?')[0];let message;
  if(method==='eligible_employees')message=[{value:'TEST-EMP',label:'UAT Person',description:'TEST-EMP'}];
  else if(method==='review')message=review();
  else if(method==='confirm_attendance'){closed=true;message={period:'TEST-PERIOD',status:'Closed'};}
  else if(method==='calculate'||method==='salary_review')message={payroll_entry:'TEST-PAYROLL',currency:'INR',token:'salary-token',issues:[],rows:[{employee:'TEST-EMP',employee_name:'UAT Person',payable_days:31,gross:27000,deductions:3240,net:23760,components:[{component:'Provident Fund',amount:3240,type:'deductions'}]}]};
  else if(method==='generate'){generated++;message={created:['TEST-SLIP'],status:'Generated'};}
  else throw Error('Unexpected endpoint '+method);
  await route.fulfill({json:{message}});
 });
 await page.goto(base+'/app/payroll-entry/new-payroll-entry-ui-fixture',{waitUntil:'domcontentloaded'});
 await page.waitForSelector('.sr-guide-month');
 await page.locator('.sr-guide-month').fill('2026-10');await page.locator('.sr-guide-month').dispatchEvent('change');
 await page.waitForTimeout(700);
 await page.getByRole('button',{name:'Select all eligible employees',exact:true}).click();
 await page.getByRole('button',{name:'Review attendance',exact:true}).click();
 await page.getByRole('button',{name:'Confirm & finalise attendance',exact:true}).click();
 await page.getByRole('button',{name:'Yes',exact:true}).click();
 await page.getByRole('button',{name:'Calculate & review salary',exact:true}).click();
 await page.getByText('View breakdown',{exact:true}).click();
 if(!(await page.locator('.modal:visible').innerText()).includes('Provident Fund (deductions): 3240'))throw Error('Breakdown missing');
 await page.screenshot({path:process.env.UAT_SCREENSHOT || 'tmp/payroll-guide-salary-ui-fixture.png',fullPage:true});
 await page.getByRole('button',{name:'Generate salary slips',exact:true}).click();
 await page.getByRole('button',{name:'Yes',exact:true}).click();
 await page.getByText('Salary slips generated',{exact:true}).waitFor();
 if(generated!==1)throw Error('Duplicate generate');
 if(errors.length)throw Error(errors.join('; '));
 console.log('PASS UI fixture journey: review, explicit close confirmation, salary preview/breakdown, generation confirmation and completion. Backend endpoints mocked; no business data changed.');
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
