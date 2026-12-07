const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const root=path.join(__dirname,'..');
(async()=>{
 const browser=await chromium.launch({headless:true});const checks=[];
 try {
 const page=await browser.newPage({viewport:{width:390,height:844}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 let app={name:'RECOVERY-TEST',candidate_name:'Recovery Test',email:'synthetic@example.invalid',status:'Draft',category:'Fresher',joining_date:'2026-11-17',revision:1,genders:['Male'],details:{first_name:'Saved'},documents:[]};
 app.required_fields=['pan_number','aadhaar_number'];
 let expire=false,expiredLink=false,offline=false,slow=false,csrf=false,otpRequests=0,saves=0;
 await page.addInitScript(()=>{const original=window.setTimeout;window.setTimeout=(fn,ms,...args)=>original(fn,ms===30000||ms===90000?80:ms,...args);});
 await page.route('**/*',async route=>{
  const url=route.request().url();
  if(url.includes('/api/method/')){
   const method=url.split('.').at(-1),args=route.request().postDataJSON();let message;
   if(method==='invitation_status')message={available:!expiredLink,message:'This joining invitation has expired. Ask HR to resend it.'};
   else if(method==='request_code'){otpRequests++;message={message:'Verification code sent'};}
   else if(method==='verify_code'){expire=false;message={session:'synthetic-session',application:app};}
   else if(method==='candidate_save'){
    saves++;
    if(offline)return route.abort('internetdisconnected');
    if(slow){await new Promise(r=>setTimeout(r,250));try{await route.abort('timedout')}catch(_){}return;}
    if(csrf){csrf=false;return route.fulfill({status:403,contentType:'application/json',body:JSON.stringify({exc_type:'CSRFTokenError'})});}
    if(expire)return route.fulfill({status:403,contentType:'application/json',body:JSON.stringify({exc_type:'PermissionError',_server_messages:JSON.stringify([JSON.stringify({message:'Your session expired. Verify your invitation again.'})])})});
    app={...app,details:args.details,revision:app.revision+1};message=app;
   }else if(method==='submit'){app={...app,status:'Submitted',revision:app.revision+1};return route.abort('connectionreset');}
   else message=app;
   return route.fulfill({contentType:'application/json',body:JSON.stringify({message})});
  }
  if(url.includes('joining_portal.js'))return route.fulfill({contentType:'application/javascript',body:fs.readFileSync(path.join(root,'public/js/joining_portal.js'),'utf8')});
  if(url.includes('.css'))return route.fulfill({contentType:'text/css',body:fs.readFileSync(path.join(root,'public/css/joining.css'),'utf8')});
  return route.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(root,'www/join.html'),'utf8').replace('{{ joining_csrf_token | e }}','fresh-csrf')});
 });
 const idle=()=>page.waitForFunction(()=>!document.querySelector('[aria-busy="true"]'));
 const verify=async()=>{await page.click('#request-code');await idle();await page.fill('#otp','123456');await page.click('#verify-code');await idle();};
 await page.goto('http://synthetic.test/join#synthetic-invitation');await verify();
 assert.match(await page.locator('label').filter({has:page.locator('[name=pan_number]')}).innerText(),/\*/);
 await page.fill('[name=alternate_mobile_no]','9999999997');
 await page.click('#save-progress');await idle();assert.equal(app.details.alternate_mobile_no,'9999999997');checks.push('Alternate number saved and mandatory identity fields marked');
 await page.fill('[name=first_name]','Unsaved candidate');
 page.once('dialog',dialog=>dialog.dismiss());await page.click('#refresh-status');await idle();
 assert.equal(await page.inputValue('[name=first_name]'),'Unsaved candidate');checks.push('Refresh status cannot silently discard edits');
 expire=true;await page.click('#save-progress');await idle();await page.locator('#reauth-panel').waitFor();
 assert.equal(await page.inputValue('[name=first_name]'),'Unsaved candidate');
 await page.click('#resume-code');await idle();await page.fill('#resume-otp','123456');await page.click('#resume-verify');await idle();
 assert.equal(await page.inputValue('[name=first_name]'),'Unsaved candidate');await page.click('#save-progress');await idle();assert.equal(app.details.first_name,'Unsaved candidate');checks.push('Session expiry, inline OTP, restored draft and save');
 assert(page.url().endsWith('#synthetic-invitation'));await page.reload();await verify();assert.equal(await page.inputValue('[name=first_name]'),'Unsaved candidate');checks.push('Refresh retains invitation and resumes saved draft after OTP');
 await page.fill('[name=first_name]','Network draft');offline=true;await page.click('#save-progress');await idle();assert.match(await page.locator('#join-message').innerText(),/Connection interrupted/);assert.equal(await page.inputValue('[name=first_name]'),'Network draft');offline=false;await page.click('#save-progress');await idle();checks.push('Offline failure preserves entries and permits retry');
 await page.fill('[name=first_name]','Slow draft');slow=true;await page.click('#save-progress');await idle();assert.match(await page.locator('#join-message').innerText(),/timed out/);assert(await page.locator('#save-progress').isEnabled());assert.equal(await page.inputValue('[name=first_name]'),'Slow draft');slow=false;checks.push('Bounded request timeout releases controls and preserves entries');
 csrf=true;const previous=saves;await page.click('#save-progress');await idle();assert.equal(saves,previous+2);assert.equal(app.details.first_name,'Slow draft');checks.push('Changed browser CSRF session refreshes safely and retries rejected request');
 await page.click('[data-step="4"]');await idle();await page.click('#submit-application');await idle();assert.match(await page.locator('#join-message').innerText(),/declaration/);await page.check('#declaration');await page.click('#submit-application');await idle();assert.match(await page.locator('#join-message').innerText(),/Complete required fields/);assert.equal(app.status,'Draft');
 await page.click('[data-step="0"]');await idle();await page.fill('[name=pan_number]','ABCDE1234F');await page.fill('[name=aadhaar_number]','234567890123');await page.click('[data-step="4"]');await idle();await page.check('#declaration');await page.click('#submit-application');await idle();assert.equal(app.status,'Submitted');assert.equal(await page.locator('#submit-application').count(),0);checks.push('PAN/Aadhaar and declaration required; lost submission response reconciles saved status without duplicate submit');
 assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);checks.push('No candidate details or verified sessions stored in browser storage');
 await page.screenshot({path:path.join(root,'tmp/joining-recovery-mobile.png'),fullPage:true});
 expiredLink=true;await page.reload();const before=otpRequests;await page.click('#request-code');await idle();assert.equal(otpRequests,before);assert.match(await page.locator('#join-message').innerText(),/expired/);checks.push('Expired invitation gives clear HR-resend guidance without requesting OTP');
 assert.deepEqual(errors,[]);console.log(JSON.stringify({passed:checks.length,checks}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
