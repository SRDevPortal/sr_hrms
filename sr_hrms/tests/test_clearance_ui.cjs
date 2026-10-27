// Synthetic clearance fixture only, email disabled; real employees are untouched.
const {chromium}=require('playwright'),fs=require('fs'),assert=require('assert');
(async()=>{const f=JSON.parse(fs.readFileSync(process.argv[2]));assert(f.synthetic);const out=process.argv[3];fs.mkdirSync(out,{recursive:true});const checks=[],errors=[];
 const b=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,args:['--no-sandbox']});
 try{
  async function tab(role,viewport){const ctx=await b.newContext({viewport});await ctx.addCookies([{name:'sid',value:f.sessions[role],url:'http://localhost:8022'}]);const p=await ctx.newPage();p.on('pageerror',e=>errors.push(e.message));await p.goto('http://localhost:8022/app/exit-clearance');await p.locator('.cl-stats').waitFor();return p;}
  async function open(p){await p.locator('[data-open="'+f.case+'"]').click();await p.locator('.cl-cards').waitFor();}
  async function submit(p){await p.locator('.modal:visible .modal-footer .btn-primary').click();await p.locator('.modal:visible').waitFor({state:'hidden'});}
  async function act(p,action,id,note){await p.locator(`[data-action="${action}"][data-task="${id}"]`).click();await p.locator('.modal:visible textarea[data-fieldname="note"]').fill(note);}
  const hr=await tab('hr',{width:1500,height:1000});await hr.waitForFunction(()=>getComputedStyle(document.querySelector('.cl-stats')).display==='grid');await hr.screenshot({path:out+'/register.png',fullPage:true});checks.push('HR dashboard');
  await open(hr);await act(hr,'request','0','Please confirm that all equipment was returned.');await submit(hr);await hr.locator('[data-task-card="0"] .cl-action-required').waitFor();checks.push('Approver requests action');
  const employee=await tab('employee',{width:390,height:844});await open(employee);assert.equal(await employee.locator('[data-action="clear"]').count(),0);assert(await employee.locator('.cl-workspace').evaluate(x=>x.scrollWidth<=x.clientWidth+1));await employee.screenshot({path:out+'/employee-mobile.png',fullPage:true});
  await act(employee,'respond','0','All equipment was returned to the IT desk.');await submit(employee);await employee.locator('[data-task-card="0"] .cl-in-review').waitFor();checks.push('Employee mobile response and role restrictions');
  const other=await tab('other',{width:1200,height:900});await other.getByText('No clearances to show').waitFor();checks.push('Unrelated employee privacy');
  await hr.reload();await hr.locator('.cl-stats').waitFor();await open(hr);
  await hr.screenshot({path:out+'/departments.png',fullPage:true});
  for(const id of ['0','1']){await act(hr,'clear',id,'Checklist verified by the assigned reviewer.');await hr.locator('.modal:visible input[data-fieldname="check_0"]').check();await submit(hr);await hr.locator(`[data-task-card="${id}"] .cl-cleared`).waitFor();}
  await hr.locator('.cl-heading .cl-ready-for-hr-review').waitFor();checks.push('Department checklists and ready-for-review status');
  await act(hr,'finalize','','Final HR review completed.');await submit(hr);await hr.locator('.cl-heading .cl-completed').waitFor();await hr.screenshot({path:out+'/completed.png',fullPage:true});checks.push('Final HR clearance and native separation link');
  await act(hr,'reopen','0','Additional handover verification required.');await submit(hr);await hr.locator('[data-task-card="0"] .cl-pending').waitFor();checks.push('Reopening resets approval');
  await hr.locator('[data-action="home"]').click();await hr.locator('[data-action="settings"]').click();await hr.locator('.modal:visible .grid-body').waitFor();await hr.screenshot({path:out+'/settings.png',fullPage:true});checks.push('Configurable department settings');
  assert.deepEqual(errors,[]);fs.writeFileSync(out+'/results.json',JSON.stringify({checks,errors},null,2));console.log(JSON.stringify({checks,errors}));
 }finally{await b.close();}
})().catch(e=>{console.error(e);process.exit(1)});
