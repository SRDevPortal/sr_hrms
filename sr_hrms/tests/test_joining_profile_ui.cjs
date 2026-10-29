// Browser UI regression; synthetic API responses only, no email or live records.
// NODE_PATH must include Playwright; JQUERY_PATH points to a local jquery.min.js.
const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const root=path.join(__dirname,'..');
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l9sAAAAASUVORK5CYII=','base64');
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE?{executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE}:{})});
 try{
  const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
  let app={name:'SYNTHETIC',candidate_name:'Test Candidate',email:'test@example.invalid',status:'Draft',category:'Fresher',joining_date:'2026-11-01',revision:1,genders:['Male'],details:{first_name:'Test'},documents:[{code:'pan',label:'PAN Card',required:true,stage:'Approval',status:'Missing',versions:[]},{code:'aadhaar',label:'Aadhaar Front',required:true,stage:'Approval',status:'Missing',versions:[]}]};
  let releaseUpload,uploadStarted=false;
  await page.route('**/*',async route=>{
   const url=route.request().url();
   if(url.includes('/api/method/')){
    const method=url.split('.').at(-1),args=route.request().postDataJSON();let message;
    if(method==='request_code')message={message:'Synthetic code ready'};
    else if(method==='verify_code')message={session:'synthetic-session',application:app};
    else if(method==='candidate_save'){app={...app,revision:app.revision+1,details:args.details};message=app;}
    else if(method==='upload'){
     uploadStarted=true;await new Promise(resolve=>releaseUpload=resolve);
     app={...app,revision:app.revision+1,documents:app.documents.map(d=>d.code===args.code?{...d,status:'Uploaded',versions:[{filename:args.filename,file:'synthetic'}]}:d)};message=app;
    }else message=app;
    return route.fulfill({contentType:'application/json',body:JSON.stringify({message})});
   }
   return route.fulfill({contentType:'text/html',body:'<main id="joining-portal" class="joining-shell"><div id="join-message"></div><div id="join-content"></div></main>'});
  });
  await page.goto('http://synthetic.test/join#test');
  await page.addScriptTag({path:path.join(root,'public/js/joining_portal.js')});
  const idle=()=>page.waitForFunction(()=>!document.querySelector('[aria-busy="true"]'));
  await page.getByRole('button',{name:'Send verification code'}).click();await idle();
  await page.locator('#otp').fill('123456');await page.getByRole('button',{name:'Verify & continue'}).click();await idle();
  await page.locator('[name=pan_number]').fill('ABCDE1234F');await page.locator('[name=aadhaar_number]').fill('234567890123');
  await page.locator('[data-step="1"]').click();await idle();
  await page.getByRole('button',{name:'Add qualification'}).click();await idle();
  await page.locator('[data-field=qualification]').fill('BSc');await page.locator('[data-field=institution]').fill('Synthetic University');
  await page.getByRole('button',{name:'Add employment'}).click();await idle();
  await page.locator('[data-field=employer]').fill('Synthetic Company');await page.locator('[data-field=designation]').fill('Engineer');
  await page.locator('[data-field=from_date]').fill('2020-01-01');await page.locator('[data-field=to_date]').fill('2024-01-01');
  await page.locator('[data-step="3"]').click();await idle();
  assert.equal(app.details.pan_number,'ABCDE1234F');assert.equal(app.details.education_rows[0].institution,'Synthetic University');assert.equal(app.details.experience_rows[0].employer,'Synthetic Company');
  await page.locator('[data-upload=pan]').setInputFiles({name:'PAN.png',mimeType:'image/png',buffer:png});
  await page.getByText(/Uploading PAN.png/).waitFor();assert(uploadStarted);
  assert(await page.locator('[data-upload=aadhaar]').isDisabled());assert(await page.getByRole('button',{name:'Continue',exact:true}).isDisabled());
  releaseUpload();await idle();await page.getByText('Saved: PAN.png. Uploaded — awaiting HR verification.').waitFor();
  await page.locator('[data-step="1"]').click();await idle();await page.getByRole('button',{name:'Remove record'}).first().click();await idle();assert.equal(app.details.education_rows.length,0);
  assert.deepEqual(errors,[]);

  const profile=await browser.newPage();profile.on('pageerror',e=>errors.push(e.message));
  await profile.route('**/doc?**',r=>r.fulfill({contentType:'image/png',body:png}));
  await profile.route('http://profile.test/',r=>r.fulfill({contentType:'text/html',body:'<div id="profile"></div>'}));
  await profile.goto('http://profile.test/');await profile.addScriptTag({path:process.env.JQUERY_PATH});
  await profile.evaluate(()=>{
   window.profileData={employee:'EMP-TEST',is_hr:false,letters:[],documents:[{key:'pan',label:'PAN Card',filename:'PAN.png',version:1,status:'Verified',url:'/doc?file=pan',latest:true,application:'APP',code:'pan',correction_open:false}]};
   window.frappe={session:{user:'employee@example.invalid'},utils:{escape_html:s=>$('<div>').text(s).html()},user:{has_role:()=>false},ui:{form:{on:(dt,handler)=>window.handler=handler},Dialog:class{constructor(){this.fields_dict={documents:{$wrapper:$('<div>').appendTo('#profile')}};}show(){}}},call:async()=>({message:window.profileData}),show_alert(){}};
  });
  await profile.addScriptTag({path:path.join(root,'public/js/profile_documents.js')});
  await profile.evaluate(async()=>{let open;window.handler.refresh({doc:{name:'EMP-TEST',user_id:'employee@example.invalid'},is_new:()=>false,add_custom_button:(label,fn)=>open=fn});await open();});
  await profile.getByRole('heading',{name:'PAN Card'}).waitFor();assert.equal(await profile.locator('input[type=file]').count(),0);assert.equal(await profile.getByRole('button',{name:'Request correction'}).count(),0);
  await profile.getByRole('button',{name:'Preview',exact:true}).click();await profile.waitForFunction(()=>document.querySelector('.document-preview img')?.naturalWidth>0);
  await profile.evaluate(async()=>{document.querySelector('#profile').innerHTML='';profileData.documents[0].correction_open=true;let open;handler.refresh({doc:{name:'EMP-TEST',user_id:'employee@example.invalid'},is_new:()=>false,add_custom_button:(label,fn)=>open=fn});await open();});
  assert.equal(await profile.locator('input[type=file]').count(),1);assert.deepEqual(errors,[]);
  console.log('PASS: browser candidate fields/history/removal, upload locking/status, named profile preview and correction-only upload');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
