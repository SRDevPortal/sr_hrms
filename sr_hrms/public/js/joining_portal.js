/* Only the opaque, server-expiring session is kept in tab sessionStorage.
 * Candidate form data stays in memory; the invitation stays in the fragment. */
(() => {
  const root = document.querySelector('#joining-portal');
  if (!root) return;
  const content = root.querySelector('#join-content'), message = root.querySelector('#join-message');
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let token = location.hash.slice(1), session = '', app = null, step = 0, busy = false;
  let dirty=false, lastActivity=Date.now(), lastHeartbeat=Date.now(), heartbeatBusy=false, recoveryBase=null;
  const sessionKey='sr_hrms.joining.session';
  function storedSession(){try{return sessionStorage.getItem(sessionKey)||'';}catch(_){return '';}}
  function rememberSession(value){
    session=value;
    try{if(value)sessionStorage.setItem(sessionKey,value);else sessionStorage.removeItem(sessionKey);}catch(_){}
  }
  function forgetRejectedSession(value){
    if(storedSession()===value){try{sessionStorage.removeItem(sessionKey);}catch(_){}content.querySelector('#resume-session')?.remove();}
  }
  async function resumeSession(){
    const saved=storedSession();if(!saved||!token)return;
    // Server validates both the session and the invitation before returning data.
    const restored=await call('candidate_view',{session:saved,token});
    session=saved;app=restored;dirty=false;recoveryBase=null;
    lastActivity=lastHeartbeat=Date.now();render();notice('Session restored. Your saved progress is ready.');
  }
  const sections = [
    ['Personal details', [['first_name','First name *'],['middle_name','Middle name'],['last_name','Last name'],['father_name',"Father's name"],['mother_name',"Mother's name"],['email','Email ID','verified-email'],['preferred_name','Preferred name'],['date_of_birth','Date of birth *','date'],['gender','Gender *','gender'],['mobile_no','Mobile number *','tel'],['alternate_mobile_no','Alternate mobile number','tel'],['pan_number','PAN number (e.g. ABCDE1234F)'],['aadhaar_number','Aadhaar number (12 digits)'],['marital_status','Marital status','marital'],['blood_group','Blood group','blood'],['nationality','Nationality'],['address','Current address *','textarea'],['city','City (required to copy address to profile)'],['state','State (required to copy address to profile)'],['pin_code','Current PIN code'],['permanent_address','Permanent address','textarea'],['permanent_city','Permanent city'],['permanent_state','Permanent state'],['permanent_pin_code','Permanent PIN code']]],
    ['Contacts & background', [['emergency_name','Emergency contact name *'],['emergency_relationship','Relationship *'],['emergency_phone','Emergency phone *','tel'],['relative_name','Blood relative name'],['relative_phone','Blood relative phone','tel'],['relative_aadhaar','Blood relative Aadhaar ID'],['education','Education details','textarea'],['previous_employment','Previous employment details','textarea']]],
    ['Bank details', [['bank_holder','Account holder'],['bank_name','Bank name'],['bank_account_number','Account number'],['ifsc_code','IFSC'],['uan','UAN (if applicable)'],['pf_member_id','PF member ID (if applicable)'],['esic_ip_number','ESIC IP number (if applicable)'],['notes','Notes for HR','textarea']]],
    ['Documents', []], ['Review & submit', []]
  ];
  const notice = (text, error=false) => {
    message.className='notice '+(error?'error':'success');message.textContent=text;
    const summary=content.querySelector('#join-action-message');
    if(summary){summary.className='notice '+(error?'error':'success');summary.textContent=text;summary.hidden=false;summary.setAttribute('role',error?'alert':'status');}
  };
  function clearErrors(){
    content.querySelectorAll('.field-error').forEach(el=>el.remove());
    content.querySelectorAll('[aria-invalid]').forEach(el=>{el.removeAttribute('aria-invalid');el.removeAttribute('aria-describedby');});
    const summary=content.querySelector('#join-action-message');if(summary){summary.hidden=true;summary.textContent='';}
  }
  function fieldTarget(key){
    if(key==='declaration')return content.querySelector('#declaration');
    const [group,row,field]=key.split('.');
    if(group==='document')return [...content.querySelectorAll('[data-upload]')].find(el=>el.dataset.upload===row);
    if(field)return [...content.querySelectorAll('[data-history]')].find(el=>el.dataset.history===group&&el.dataset.row===row&&el.dataset.field===field);
    return [...content.querySelectorAll('[name]')].find(el=>el.name===key);
  }
  function errorStep(key){
    if(key==='declaration')return 4;
    if(key.startsWith('document.'))return 3;
    if(key.startsWith('education_rows.')||key.startsWith('experience_rows.'))return 1;
    return sections.findIndex(section=>section[1].some(field=>field[0]===key));
  }
  function showError(error, navigate=true){
    const fields=error.fields||{}, first=Object.keys(fields)[0], destination=first?errorStep(first):-1;
    if(navigate&&destination>=0&&destination!==step){
      recoveryBase=recoveryBase||app.details;
      app.details=readDetails();step=destination;render();
    }
    clearErrors();notice(error.message,true);
    for(const [key,text] of Object.entries(fields)){
      const target=fieldTarget(key);if(!target)continue;
      const hint=document.createElement('span');hint.className='field-error';hint.id='join-error-'+key.replace(/[^a-z0-9_-]/gi,'-');hint.textContent=text;
      target.setAttribute('aria-invalid','true');target.setAttribute('aria-describedby',hint.id);target.after(hint);
    }
    const summary=content.querySelector('#join-action-message');
    if(summary)for(const [key,text] of Object.entries(fields)){
      if(errorStep(key)<0)continue;
      const link=document.createElement('button');link.type='button';link.className='error-link';link.textContent=text;
      link.onclick=()=>{showError(Object.assign(new Error(error.message),{fields:{[key]:text,...fields}}));fieldTarget(key)?.focus();};summary.appendChild(link);
    }
    (first&&fieldTarget(first)||summary||message).scrollIntoView?.({block:'center',behavior:'smooth'});
    if(first)fieldTarget(first)?.focus();
  }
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
      if(args.session&&value.exc_type==='PermissionError')forgetRejectedSession(args.session);
      const error=new Error(text);error.fields=value.joining_field_errors||{};error.reverify=value.exc_type==='PermissionError'&&/session expired/i.test(text);throw error;
    }
    if(args.session)lastHeartbeat=Date.now();
    return value.message;
  }
  async function run(action) {
    if(busy)return;
    let failure;clearErrors();busy=true;root.classList.add('busy');root.setAttribute('aria-busy','true');
    const controls=[...root.querySelectorAll('button,input,select,textarea')].map(el=>[el,el.disabled]);
    controls.forEach(([el])=>el.disabled=true);
    try {await action();}catch(e){failure=e;}finally{
      controls.forEach(([el,disabled])=>{if(el.isConnected)el.disabled=disabled;});
      busy=false;root.classList.remove('busy');root.removeAttribute('aria-busy');
      if(failure){showError(failure);if(failure.reverify)showRecovery();}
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
    content.innerHTML=`<section class="card"><h2>Verify your invitation</h2><p>We will send a code to the email address HR invited. Your link remains private.</p>${token?'<button id="request-code">Send verification code</button>':'<p class="notice">Open the joining link HR sent you. If you refreshed this page, reopen the original invitation.</p>'}<div id="code-form"></div>${token&&storedSession()?'<button class="secondary" id="resume-session">Resume verified session</button>':''}</section>`;
    content.querySelector('#resume-session')?.addEventListener('click',()=>run(resumeSession));
    content.querySelector('#request-code')?.addEventListener('click',()=>run(async()=>{
      const state=await call('invitation_status',{token});
      if(state.available===false)throw new Error(state.message);
      const result=await call('request_code',{token});notice(result.message);
      content.querySelector('#code-form').innerHTML='<label>Verification code<input id="otp" inputmode="numeric" autocomplete="one-time-code" maxlength="6"></label><div class="actions"><button id="verify-code">Verify & continue</button></div>';
      content.querySelector('#verify-code').onclick=()=>run(async()=>{const result=await call('verify_code',{token,code:content.querySelector('#otp').value});rememberSession(result.session);app=result.application;dirty=false;recoveryBase=null;lastActivity=lastHeartbeat=Date.now();notice('Email verified. Your progress can be saved at any step.');render();});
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
    const summary=content.querySelector('#join-action-message');
    if(summary)summary.before(panel);else message.after(panel);
    panel.scrollIntoView?.({block:'center',behavior:'smooth'});
    panel.querySelector('#resume-code').onclick=()=>run(async()=>{const state=await call('invitation_status',{token});if(state.available===false)throw new Error(state.message);const result=await call('request_code',{token});notice(result.message);});
    panel.querySelector('#resume-verify').onclick=()=>run(async()=>{
      const local=readDetails(),before=recoveryBase||app.details,wasDirty=dirty;
      const result=await call('verify_code',{token,code:panel.querySelector('#resume-otp').value});
      rememberSession(result.session);app=result.application;
      let conflict=false;
      if(wasDirty&&editable())for(const key of Object.keys(local))if(JSON.stringify(local[key])!==JSON.stringify(before[key])){
        if(JSON.stringify(app.details[key])!==JSON.stringify(before[key])&&JSON.stringify(app.details[key])!==JSON.stringify(local[key]))conflict=true;
        app.details[key]=local[key];
      }
      dirty=wasDirty&&editable();recoveryBase=null;lastActivity=lastHeartbeat=Date.now();panel.remove();render();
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
    if(type==='verified-email')return `<label>Email ID *<input type="email" value="${esc(app.email)}" readonly aria-label="Verified invitation email"></label>`;
    label=label.replace(/ \*$/, '');
    if ((app.required_fields || []).includes(key)) label += ' *';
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
    dirty=false;recoveryBase=null;lastHeartbeat=Date.now();
  }
  function documents() {
    return `<p class="muted">PDF, JPEG or PNG. Files are stored privately. Mandatory documents need a valid upload. A missing-document explanation alone does not allow submission; HR must first approve a permitted exception.</p>`+app.documents.map(d=>`<article class="doc"><div class="doc-head"><div><h3>${esc(d.label)}</h3><small>${d.required?'Required':'If applicable'} · ${d.stage==='Joining'?'Due at joining':'HR approval required'}</small></div><span class="badge ${['Verified','Not Applicable','Waived'].includes(d.status)?'good':''}">${esc(d.status)}</span></div>${d.reason?`<p>${esc(d.reason)}</p>`:''}${d.candidate_reason?`<p class="muted">Your explanation: ${esc(d.candidate_reason)}</p>`:''}${d.versions.length?`<div class="actions"><button class="secondary download" data-code="${d.code}">Download latest (${esc(d.versions.at(-1).filename)})</button></div>`:''}${d.code==='physical_photos'?`<p class="muted">HR will record physical receipt: ${d.received_count||0} of 4.</p>`:editable()&&(app.status==='Draft'||d.status==='Rejected')&&!['Verified','Waived','Not Applicable'].includes(d.status)?`<label class="small">Upload / replace evidence<input type="file" accept=".pdf,.jpg,.jpeg,.png" data-upload="${d.code}"></label>${!d.required||d.waivable?`<div class="actions"><button class="secondary explain" data-code="${d.code}">Explain missing / not applicable</button></div>`:''}`:''}</article>`).join('');
  }
  function agreements() {
    if (!app.agreements?.length) return '';
    return '<h3>Documents to sign</h3>' + app.agreements.map((row, i) => {
      const t = row.text;
      return `<article class="doc" data-agreement="${i}">
        <h3>${esc(t.title)} · ${esc(t.version_label)}</h3>
        <p class="muted">${esc(t.company)} · ${esc(t.candidate)}</p>
        <div style="white-space:pre-wrap;overflow-wrap:anywhere;max-height:22rem;overflow:auto" tabindex="0">${esc(t.body)}</div>
        ${row.signed ? `<p>${esc(t.consent)}</p><p>Signed by ${esc(row.signed.name)} · ${esc(row.signed.at)}</p>
          <button class="secondary" data-receipt>Download signed record</button>` :
          editable() ? `<label><input type="checkbox" style="display:inline;width:auto"> ${esc(t.consent)}</label>
          <label>Type your name exactly as invited<input type="text" autocomplete="off"></label>
          <button data-sign>Sign document</button>` : '<p>Unsigned</p>'}
      </article>`;
    }).join('');
  }
  function render() {
    content.innerHTML=`<section class="card"><div class="doc-head"><div><h2>${esc(app.candidate_name)}</h2><p class="muted">${esc(app.email)} · Joining ${esc(app.joining_date)} · ${esc(app.category)}</p></div><span class="badge">${esc(app.status)}</span></div><div class="actions"><button class="secondary" id="refresh-status">Refresh status</button></div>${app.feedback?`<div class="notice">HR feedback: ${esc(app.feedback)}</div>`:''}${!editable()?'<p class="notice">Your submission is read-only. HR will contact you if updates are required.</p>':''}</section><nav class="steps" aria-label="Joining steps">${sections.map(([title],i)=>`<button class="${step===i?'active':''}" data-step="${i}">${i+1}. ${title}</button>`).join('')}</nav><section class="card"><h2>${sections[step][0]}</h2>${step<3?`<div class="grid">${sections[step][1].map(input).join('')}</div>${step===1?histories():''}`:step===3?documents():`${agreements()}<p>Review your information and document explanations before submitting. Submission does not activate your employee account.</p><p>${app.documents.filter(d=>d.status==='Verified').length} documents verified; ${app.documents.filter(d=>d.required&&['Missing','Rejected'].includes(d.status)).length} required items outstanding (including joining-day items).</p><label><input id="declaration" type="checkbox" style="display:inline;width:auto"> I confirm the information provided is accurate and ready for HR review.</label>`}<div id="join-action-message" class="notice" hidden tabindex="-1" aria-live="polite"></div><div class="actions">${editable()?'<button class="secondary" id="save-progress">Save progress</button>':''}${step>0?'<button class="secondary" id="back-step">Back</button>':''}${step<4?'<button id="next-step">Continue</button>':editable()?'<button id="submit-application">Submit for HR review</button>':''}</div></section>`;
    if(!editable())content.querySelector('#declaration')?.closest('label').remove();
    if (step === 4 && app.agreements?.length) {
      content.querySelectorAll('[data-agreement]').forEach(card => {
        const row = app.agreements[Number(card.dataset.agreement)];
        card.querySelector('[data-sign]')?.addEventListener('click', () => run(async () => {
          const consent = Number(card.querySelector('[type=checkbox]').checked);
          const typed_name = card.querySelector('[type=text]').value;
          if (!consent || !typed_name.trim()) throw new Error('Confirm consent and type your invited name.');
          app = await call('sign_agreement', {session, revision:app.revision, digest:row.digest, typed_name, consent});
          render();
          notice('Signature recorded.');
        }));
        card.querySelector('[data-receipt]')?.addEventListener('click', () => {
          const a = document.createElement('a');
          a.href = URL.createObjectURL(new Blob([row.receipt], {type:'text/html;charset=UTF-8'}));
          a.download = 'signed-' + row.digest.slice(0,12) + '.html';
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        });
      });
    }
    content.querySelector('#refresh-status').onclick=()=>run(async()=>{if(dirty&&!confirm('You have unsaved changes. Refresh status will replace them with the saved version. Continue?'))return;const latest=await call('candidate_view',{session});app=latest;dirty=false;render();notice('Application status refreshed.');});
    content.querySelectorAll('[data-add-history]').forEach(el=>el.onclick=()=>run(async()=>{await save();const key=el.dataset.addHistory;app.details[key]=[...(app.details[key]||[]),{}];dirty=true;render();}));
    content.querySelectorAll('[data-remove-history]').forEach(el=>el.onclick=()=>run(async()=>{const details={...app.details};content.querySelectorAll('[name]').forEach(input=>details[input.name]=input.value);captureHistory(details);details[el.dataset.removeHistory].splice(Number(el.dataset.row),1);app=await call('candidate_save',{session,revision:app.revision,details});render();}));
    content.querySelectorAll('[data-step]').forEach(el=>el.onclick=()=>run(async()=>{await save();step=Number(el.dataset.step);render();}));
    content.querySelector('#save-progress')?.addEventListener('click',()=>run(async()=>{await save();notice('Progress saved. Reopen your invitation and verify again to return later.');}));
    for(const [id,delta] of [['back-step',-1],['next-step',1]])content.querySelector('#'+id)?.addEventListener('click',()=>run(async()=>{await save();step+=delta;render();}));
    content.querySelector('#submit-application')?.addEventListener('click',()=>run(async()=>{
      if(!content.querySelector('#declaration').checked)throw Object.assign(new Error('Confirm your declaration before submitting.'),{fields:{declaration:'Confirm your declaration before submitting.'}});
      const details=readDetails();
      const missing=(app.required_fields||[]).filter(key=>!String(details[key]||'').trim());
      if(missing.length)throw Object.assign(new Error('Complete required fields before submitting. Your draft can still be saved.'),{fields:Object.fromEntries(missing.map(key=>[key,'Enter '+(sections.flatMap(section=>section[1]).find(field=>field[0]===key)?.[1].replace(/ \*$/,'')||key)+'.']))});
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
  const activity=()=>{lastActivity=Date.now();void heartbeat();};
  root.addEventListener('pointerdown',activity);
  root.addEventListener('keydown',activity);
  window.addEventListener('scroll',activity,{passive:true});
  window.addEventListener('focus',activity);
  window.addEventListener('hashchange',()=>location.reload());
  document.addEventListener?.('visibilitychange',()=>{if(!document.hidden)activity();});
  window.addEventListener('beforeunload',event=>{if(dirty){event.preventDefault();event.returnValue='';}});
  async function heartbeat(){
    if(!session||busy||heartbeatBusy||document.hidden||root.querySelector('#reauth-panel')||Date.now()-lastActivity>300000||Date.now()-lastHeartbeat<60000)return;
    heartbeatBusy=true;
    try{await call('keep_alive',{session});}
    catch(error){if(error.reverify){notice(error.message,true);showRecovery();}}
    finally{heartbeatBusy=false;}
  }
  setInterval(heartbeat,30000);
  gate();
  if(token&&storedSession())void run(resumeSession);
})();
