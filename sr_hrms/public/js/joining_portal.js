/* Verified session and form data stay in memory. Invitation stays in the
 * fragment (never HTTP/query/referrer) so refresh can verify and resume. */
(() => {
  const root = document.querySelector('#joining-portal');
  if (!root) return;
  const content = root.querySelector('#join-content'), message = root.querySelector('#join-message');
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let token = location.hash.slice(1), session = '', app = null, step = 0, busy = false;
  let dirty=false, lastActivity=Date.now(), lastHeartbeat=Date.now();
  const sections = [
    ['Personal details', [['first_name','First name *'],['middle_name','Middle name'],['last_name','Last name'],['preferred_name','Preferred name'],['date_of_birth','Date of birth *','date'],['gender','Gender *','gender'],['mobile_no','Mobile number *','tel'],['alternate_mobile_no','Alternate mobile number','tel'],['pan_number','PAN number (e.g. ABCDE1234F)'],['aadhaar_number','Aadhaar number (12 digits)'],['marital_status','Marital status','marital'],['blood_group','Blood group','blood'],['nationality','Nationality'],['address','Current address *','textarea'],['city','City (required to copy address to profile)'],['state','State (required to copy address to profile)'],['pin_code','PIN code']]],
    ['Contacts & background', [['emergency_name','Emergency contact name *'],['emergency_relationship','Relationship *'],['emergency_phone','Emergency phone *','tel'],['relative_name','Blood relative name'],['relative_phone','Blood relative phone','tel'],['relative_aadhaar','Blood relative Aadhaar ID'],['education','Education details','textarea'],['previous_employment','Previous employment details','textarea']]],
    ['Bank details', [['bank_holder','Account holder'],['bank_name','Bank name'],['bank_account_number','Account number'],['ifsc_code','IFSC'],['uan','UAN (if applicable)'],['pf_member_id','PF member ID (if applicable)'],['esic_ip_number','ESIC IP number (if applicable)'],['notes','Notes for HR','textarea']]],
    ['Documents', []], ['Review & submit', []]
  ];
  const notice = (text, error=false) => {message.className='notice '+(error?'error':'success');message.textContent=text;};
  const requestHeaders = () => ({
    'Content-Type': 'application/json',
    'X-Frappe-CSRF-Token': document.querySelector('meta[name="joining-csrf-token"]')?.content || ''
  });
  async function fetchTimed(url,options,timeout=30000) {
    const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),timeout);
    try {return await fetch(url,{...options,signal:controller.signal});}
    catch(error){throw new Error(error.name==='AbortError'?'The request timed out. Your entries are still on this page. Check the saved status before retrying.':'Connection interrupted. Your entries are still on this page. Reconnect and try again.');}
    finally {clearTimeout(timer);}
  }
  async function call(method,args={},csrfRetried=false) {
    const res = await fetchTimed('/api/method/sr_hrms.services.joining.'+method,{method:'POST',headers:requestHeaders(),body:JSON.stringify(args),credentials:'same-origin'},method==='upload'?90000:30000);
    let value;
    try {value = await res.json();}
    catch (_) {throw new Error(res.status===413?'The server rejected this file size. Try a smaller file or contact HR.':'The server could not respond. Please try again shortly.');}
    if(!res.ok || value.exc) {
      if(value.exc_type === 'CSRFTokenError') {
        if(!csrfRetried){
          const fresh=await fetchTimed('/join',{credentials:'same-origin',cache:'no-store'});
          const html=new DOMParser().parseFromString(await fresh.text(),'text/html');
          const csrf=html.querySelector('meta[name="joining-csrf-token"]')?.content;
          if(csrf){document.querySelector('meta[name="joining-csrf-token"]').content=csrf;return call(method,args,true);}
        }
        throw new Error('Your browser session changed. Reopen the original joining email link and try again.');
      }
      let text = 'This action could not complete. Please retry.';
      try {text=JSON.parse(JSON.parse(value._server_messages)[0]).message.replace(/<[^>]*>/g,'');}catch(_){}
      const error=new Error(text);error.reverify=value.exc_type==='PermissionError'&&/session expired/i.test(text);throw error;
    }
    return value.message;
  }
  async function run(action) {
    if(busy)return;
    busy=true;root.classList.add('busy');root.setAttribute('aria-busy','true');
    const controls=[...root.querySelectorAll('button,input,select,textarea')].map(el=>[el,el.disabled]);
    controls.forEach(([el])=>el.disabled=true);
    try {await action();}catch(e){notice(e.message,true);if(e.reverify)showRecovery();}finally{
      controls.forEach(([el,disabled])=>{if(el.isConnected)el.disabled=disabled;});
      busy=false;root.classList.remove('busy');root.removeAttribute('aria-busy');
    }
  }
  async function uploadDocument(el) {
    const file=el.files[0], code=el.dataset.upload;
    if(!file)return;
    const item=app.documents.find(d=>d.code===code), card=el.closest('.doc');
    card.querySelector('.upload-feedback')?.remove();
    const feedback=document.createElement('p');feedback.className='notice upload-feedback';
    feedback.setAttribute('role','status');card.appendChild(feedback);
    try {
      feedback.textContent=`Uploading ${file.name} for ${item.label}… Please wait.`;
      const limit=Number(app.upload_limit_mb)||20;if(file.size>limit*1024*1024)throw new Error('File is too large. Maximum size is '+limit+' MB.');
      const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(new Error('Could not read this file. Select it again.'));reader.readAsDataURL(file);});
      const saved=await call('upload',{session,revision:app.revision,code,filename:file.name,content:data});
      const uploaded=saved?.documents?.find(d=>d.code===code);
      if(uploaded?.status!=='Uploaded'||!uploaded.versions?.length)throw new Error('Upload was not confirmed. Refresh status before trying again.');
      app=saved;render();
      const success=document.createElement('p');success.className='notice success upload-feedback';
      success.setAttribute('role','status');success.textContent=`Saved: ${file.name}. Uploaded — awaiting HR verification.`;
      [...content.querySelectorAll('[data-upload]')].find(input=>input.dataset.upload===code)?.closest('.doc').appendChild(success);
      notice(`${item.label}: document uploaded and saved.`);
    } catch(error) {
      feedback.className='notice error upload-feedback';feedback.setAttribute('role','alert');
      feedback.textContent=`${item.label}: ${error.message} The upload has not been confirmed.`;
      el.value='';throw error;
    }
  }
  function gate() {
    content.innerHTML=`<section class="card"><h2>Verify your invitation</h2><p>We will send a code to the email address HR invited. Your link remains private.</p>${token?'<button id="request-code">Send verification code</button>':'<p class="notice">Open the joining link HR sent you. If you refreshed this page, reopen the original invitation.</p>'}<div id="code-form"></div></section>`;
    content.querySelector('#request-code')?.addEventListener('click',()=>run(async()=>{
      const state=await call('invitation_status',{token});
      if(state.available===false)throw new Error(state.message);
      const result=await call('request_code',{token});notice(result.message);
      content.querySelector('#code-form').innerHTML='<label>Verification code<input id="otp" inputmode="numeric" autocomplete="one-time-code" maxlength="6"></label><div class="actions"><button id="verify-code">Verify & continue</button></div>';
      content.querySelector('#verify-code').onclick=()=>run(async()=>{const result=await call('verify_code',{token,code:content.querySelector('#otp').value});session=result.session;app=result.application;dirty=false;lastHeartbeat=Date.now();notice('Email verified. Your progress can be saved at any step.');render();});
    }));
  }
  function readDetails(){
    const details={...app.details};content.querySelectorAll('[name]').forEach(el=>details[el.name]=el.value);
    captureHistory(details);return details;
  }
  function showRecovery(){
    if(root.querySelector('#reauth-panel')||!app)return;
    const panel=document.createElement('section');panel.className='card';panel.id='reauth-panel';
    panel.innerHTML='<h2>Verify again to continue</h2><p>Your entries are still on this page. Verify your email again, then save your progress.</p><button id="resume-code">Send a new code</button><label>Verification code<input id="resume-otp" inputmode="numeric" maxlength="6" autocomplete="one-time-code"></label><button id="resume-verify">Verify & resume</button>';
    message.after(panel);
    panel.querySelector('#resume-code').onclick=()=>run(async()=>{const state=await call('invitation_status',{token});if(state.available===false)throw new Error(state.message);const result=await call('request_code',{token});notice(result.message);});
    panel.querySelector('#resume-verify').onclick=()=>run(async()=>{
      const local=readDetails(),before=app.details,wasDirty=dirty;
      const result=await call('verify_code',{token,code:panel.querySelector('#resume-otp').value});
      session=result.session;app=result.application;
      let conflict=false;
      if(wasDirty&&editable())for(const key of Object.keys(local))if(JSON.stringify(local[key])!==JSON.stringify(before[key])){
        if(JSON.stringify(app.details[key])!==JSON.stringify(before[key])&&JSON.stringify(app.details[key])!==JSON.stringify(local[key]))conflict=true;
        app.details[key]=local[key];
      }
      dirty=wasDirty&&editable();lastHeartbeat=Date.now();panel.remove();render();
      notice(conflict?'The saved version also changed while you were away. Your typed values are restored; carefully review them before saving.':dirty?'Verified again. Your unsaved edits are restored. Review them and click Save progress.':'Verified again. Saved progress restored.',conflict);
    });
  }
  const editable = () => ['Draft','Changes Requested'].includes(app.status);
  const historyFields={education_rows:[['qualification','Qualification *'],['institution','Institution *'],['specialization','Specialization'],['from_year','From year','number'],['to_year','To year','number'],['score','Score / grade']],experience_rows:[['employer','Employer *'],['designation','Designation *'],['from_date','From date *','date'],['to_date','To date *','date'],['reason_for_leaving','Reason for leaving']]};
  function histories(){return Object.entries(historyFields).map(([key,fields])=>`<fieldset class="mt-3"><legend>${key==='education_rows'?'Education qualifications':'Previous employment'}</legend>${(app.details[key]||[]).map((row,index)=>`<div class="card"><div class="grid">${fields.map(([field,label,type])=>`<label>${esc(label)}<input data-history="${key}" data-row="${index}" data-field="${field}" type="${type||'text'}" value="${esc(row[field]||'')}" ${editable()?'':'disabled'}></label>`).join('')}</div>${editable()?`<button class="secondary" data-remove-history="${key}" data-row="${index}">Remove record</button>`:''}</div>`).join('')}${editable()?`<button class="secondary" data-add-history="${key}">Add ${key==='education_rows'?'qualification':'employment'}</button>`:''}</fieldset>`).join('');}
  function captureHistory(details){
    if(step!==1)return;
    for(const key of Object.keys(historyFields))details[key]=(app.details[key]||[]).map(row=>({...row}));
    content.querySelectorAll('[data-history]').forEach(el=>details[el.dataset.history][Number(el.dataset.row)][el.dataset.field]=el.value);
  }
  function input([key,label,type]) {
    if ((app.required_fields || []).includes(key) && !label.includes('*')) label += ' *';
    const val=app.details[key]||'', disabled=editable()?'':'disabled';
    if(type==='marital'||type==='blood'){
      const choices=type==='marital'?['Single','Married','Divorced','Widowed']:['A+','A-','B+','B-','AB+','AB-','O+','O-'];
      return `<label>${esc(label)}<select name="${key}" ${disabled}><option value="">Choose (optional)</option>${choices.map(x=>`<option ${x===val?'selected':''}>${esc(x)}</option>`).join('')}</select></label>`;
    }
    return `<label>${esc(label)}${type==='textarea'?`<textarea name="${key}" ${disabled}>${esc(val)}</textarea>`:type==='gender'?`<select name="${key}" ${disabled}><option value="">Choose</option>${(app.genders||[]).map(x=>`<option ${x===val?'selected':''}>${x}</option>`).join('')}</select>`:`<input name="${key}" type="${type||'text'}" value="${esc(val)}" ${disabled}>`}</label>`;
  }
  async function save() {
    if(!editable())return;
    const details=readDetails();
    app=await call('candidate_save',{session,revision:app.revision,details});
    dirty=false;lastHeartbeat=Date.now();
  }
  function documents() {
    return `<p class="muted">PDF, JPEG or PNG. Files are stored privately. Explain any missing evidence; HR must approve exceptions.</p>`+app.documents.map(d=>`<article class="doc"><div class="doc-head"><div><h3>${esc(d.label)}</h3><small>${d.required?'Required':'If applicable'} · ${d.stage==='Joining'?'Due at joining':'HR approval required'}</small></div><span class="badge ${['Verified','Not Applicable','Waived'].includes(d.status)?'good':''}">${esc(d.status)}</span></div>${d.reason?`<p>${esc(d.reason)}</p>`:''}${d.candidate_reason?`<p class="muted">Your explanation: ${esc(d.candidate_reason)}</p>`:''}${d.versions.length?`<div class="actions"><button class="secondary download" data-code="${d.code}">Download latest (${esc(d.versions.at(-1).filename)})</button></div>`:''}${d.code==='physical_photos'?`<p class="muted">HR will record physical receipt: ${d.received_count||0} of 4.</p>`:editable()&&(app.status==='Draft'||d.status==='Rejected')&&!['Verified','Waived','Not Applicable'].includes(d.status)?`<label class="small">Upload / replace evidence<input type="file" accept=".pdf,.jpg,.jpeg,.png" data-upload="${d.code}"></label><div class="actions"><button class="secondary explain" data-code="${d.code}">Explain missing / not applicable</button></div>`:''}</article>`).join('');
  }
  function render() {
    content.innerHTML=`<section class="card"><div class="doc-head"><div><h2>${esc(app.candidate_name)}</h2><p class="muted">${esc(app.email)} · Joining ${esc(app.joining_date)} · ${esc(app.category)}</p></div><span class="badge">${esc(app.status)}</span></div><div class="actions"><button class="secondary" id="refresh-status">Refresh status</button></div>${app.feedback?`<div class="notice">HR feedback: ${esc(app.feedback)}</div>`:''}${!editable()?'<p class="notice">Your submission is read-only. HR will contact you if updates are required.</p>':''}</section><nav class="steps" aria-label="Joining steps">${sections.map(([title],i)=>`<button class="${step===i?'active':''}" data-step="${i}">${i+1}. ${title}</button>`).join('')}</nav><section class="card"><h2>${sections[step][0]}</h2>${step<3?`<div class="grid">${sections[step][1].map(input).join('')}</div>${step===1?histories():''}`:step===3?documents():`<p>Review your information and document explanations before submitting. Submission does not activate your employee account.</p><p>${app.documents.filter(d=>d.status==='Verified').length} documents verified; ${app.documents.filter(d=>d.required&&['Missing','Rejected'].includes(d.status)).length} required items outstanding (including joining-day items).</p><label><input id="declaration" type="checkbox" style="display:inline;width:auto"> I confirm the information provided is accurate and ready for HR review.</label>`}<div class="actions">${editable()?'<button class="secondary" id="save-progress">Save progress</button>':''}${step>0?'<button class="secondary" id="back-step">Back</button>':''}${step<4?'<button id="next-step">Continue</button>':editable()?'<button id="submit-application">Submit for HR review</button>':''}</div></section>`;
    if(!editable())content.querySelector('#declaration')?.closest('label').remove();
    content.querySelector('#refresh-status').onclick=()=>run(async()=>{if(dirty&&!confirm('You have unsaved changes. Refresh status will replace them with the saved version. Continue?'))return;const latest=await call('candidate_view',{session});app=latest;dirty=false;render();notice('Application status refreshed.');});
    content.querySelectorAll('[data-add-history]').forEach(el=>el.onclick=()=>run(async()=>{await save();const key=el.dataset.addHistory;app.details[key]=[...(app.details[key]||[]),{}];dirty=true;render();}));
    content.querySelectorAll('[data-remove-history]').forEach(el=>el.onclick=()=>run(async()=>{const details={...app.details};content.querySelectorAll('[name]').forEach(input=>details[input.name]=input.value);captureHistory(details);details[el.dataset.removeHistory].splice(Number(el.dataset.row),1);app=await call('candidate_save',{session,revision:app.revision,details});render();}));
    content.querySelectorAll('[data-step]').forEach(el=>el.onclick=()=>run(async()=>{await save();step=Number(el.dataset.step);render();}));
    content.querySelector('#save-progress')?.addEventListener('click',()=>run(async()=>{await save();notice('Progress saved. Reopen your invitation and verify again to return later.');}));
    for(const [id,delta] of [['back-step',-1],['next-step',1]])content.querySelector('#'+id)?.addEventListener('click',()=>run(async()=>{await save();step+=delta;render();}));
    content.querySelector('#submit-application')?.addEventListener('click',()=>run(async()=>{
      if(!content.querySelector('#declaration').checked)throw new Error('Confirm your declaration before submitting.');
      const details=readDetails();
      const missing=(app.required_fields||[]).filter(key=>!String(details[key]||'').trim());
      if(missing.length)throw new Error('Complete required fields before submitting: '+missing.map(key=>sections.flatMap(section=>section[1]).find(field=>field[0]===key)?.[1]||key).join(', ')+'. Your draft can still be saved.');
      try{await save();app=await call('submit',{session,revision:app.revision});}
      catch(error){
        let current;try{current=await call('candidate_view',{session});}catch(_){}
        if(current&&['Submitted','Resubmitted','Under Review','Approved'].includes(current.status))app=current;
        else throw error;
      }
      dirty=false;notice('Submitted. HR will review your information.');render();
    }));
    content.querySelectorAll('[data-upload]').forEach(el=>el.onchange=()=>run(()=>uploadDocument(el)));
    content.querySelectorAll('.explain').forEach(el=>el.onclick=()=>{const reason=prompt('Explain why this document is missing or not applicable. HR will review your request.');if(reason)run(async()=>{app=await call('candidate_exception',{session,revision:app.revision,code:el.dataset.code,reason});render();});});
    content.querySelectorAll('.download').forEach(el=>el.onclick=()=>run(async()=>{const res=await fetchTimed('/api/method/sr_hrms.services.joining.download',{method:'POST',headers:requestHeaders(),credentials:'same-origin',body:JSON.stringify({session,name:app.name,code:el.dataset.code})},90000);if(!res.ok)throw new Error('Download was not authorized. Verify your invitation again if your session expired.');const url=URL.createObjectURL(await res.blob());const a=document.createElement('a');a.href=url;a.download='joining-document';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}));
  }
  root.addEventListener('input',event=>{lastActivity=Date.now();if(app&&event.target.matches('[name],[data-history]'))dirty=true;});
  root.addEventListener('pointerdown',()=>lastActivity=Date.now());
  window.addEventListener('beforeunload',event=>{if(dirty){event.preventDefault();event.returnValue='';}});
  setInterval(async()=>{
    if(!session||busy||document.hidden||Date.now()-lastActivity>300000||Date.now()-lastHeartbeat<240000)return;
    lastHeartbeat=Date.now();
    try{await call('keep_alive',{session});}catch(error){if(error.reverify){notice(error.message,true);showRecovery();}}
  },60000);
  gate();
})();
