frappe.pages['joining'].on_page_load = function(wrapper) {
  const page = frappe.ui.make_app_page({parent:wrapper,title:'Joining',single_column:true});
  frappe.require('/assets/sr_hrms/css/joining.css');
  const host = $('<div class="joining-shell"></div>').appendTo(page.main);
  const esc = v => frappe.utils.escape_html(String(v ?? ''));
  let overview, app, offset=0, query='', selectedStatus='', generation=0, busy=false;
  const previewURLs=new Set();
  function clearPreviews(){previewURLs.forEach(url=>URL.revokeObjectURL(url));previewURLs.clear();}
  const call = async (method,args={}) => (await frappe.call({method:'sr_hrms.services.joining.'+method,args})).message;
  const run = async action => {
    if(busy)return;
    busy=true;host.addClass('busy').attr('aria-busy','true');
    const controls=host.find('button,input,select,textarea').toArray().map(el=>[el,el.disabled]);
    controls.forEach(([el])=>el.disabled=true);
    try {await action();}finally{
      controls.forEach(([el,disabled])=>{if(el.isConnected)el.disabled=disabled;});
      busy=false;host.removeClass('busy').removeAttr('aria-busy');
    }
  };
  async function uploadDocument(el) {
    const file=el.files[0], code=el.dataset.hrUpload;if(!file)return;
    const item=app.documents.find(d=>d.code===code), card=$(el).closest('.doc');
    card.find('.upload-feedback').remove();
    const feedback=$('<p class="notice upload-feedback" role="status"></p>').appendTo(card);
    try {
      feedback.text(`Uploading ${file.name} for ${item.label}… Please wait.`);
      if(file.size>20*1024*1024)throw new Error('File exceeds the 20 MB upload limit.');
      const content=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(new Error('Could not read this file. Select it again.'));reader.readAsDataURL(file);});
      const saved=await call('hr_upload',{name:app.name,revision:app.revision,code,filename:file.name,content});
      const uploaded=saved?.documents?.find(d=>d.code===code);
      if(uploaded?.status!=='Uploaded'||!uploaded.versions?.length)throw new Error('Upload was not confirmed. Refresh before trying again.');
      app=saved;detail();
      const input=host.find('[data-hr-upload]').toArray().find(input=>input.dataset.hrUpload===code);
      $('<p class="notice success upload-feedback" role="status"></p>').text(`Saved: ${file.name}. Uploaded — awaiting HR verification.`).appendTo($(input).closest('.doc'));
    } catch(error) {
      feedback.addClass('error').attr('role','alert').text(`${item.label}: ${error.message||'Upload failed. Check the server message and retry.'} The upload has not been confirmed.`);
      el.value='';
    }
  }
  const btn = (label, action, secondary=true) => `<button class="${secondary?'secondary':''}" data-action="${action}">${label}</button>`;
  async function dashboard() {
    clearPreviews();app=null;const seq=++generation;const result=await call('overview',{start:offset,page_length:25,search:query,status:selectedStatus});if(seq!==generation)return;overview=result;
    host.html(`<div class="eyebrow">People / Onboarding</div><h1>Welcome your next teammate</h1><p class="muted">Invite, verify and prepare employees for their first day.</p><div class="actions">${overview.manage?btn('New invitation','new',false)+btn('Checklist templates','templates'):''}${overview.admin?btn('Joining settings','settings'):''}${btn('Refresh','refresh')}</div>${!overview.enabled?'<div class="notice">Joining is disabled. Review settings before enabling live invitations.</div>':''}${!overview.email_ready?'<div class="notice">Outgoing email is not configured. Invitations cannot be sent yet.</div>':''}<div class="notice" id="join-scanner-status" role="status">Checking document scanner...</div><div class="stats">${[['Applications',overview.stats.total],['Awaiting review',overview.stats.review],['Approved',overview.stats.approved],['Converted',overview.stats.converted]].map(([title,count])=>`<div class="stat">${title}<strong>${count}</strong></div>`).join('')}</div><section class="card"><div class="grid"><label>Find candidate<input id="join-search" placeholder="Name or email"></label><label>Status<select id="join-filter"><option value="">All statuses</option>${['Draft','Submitted','Under Review','Changes Requested','Resubmitted','Approved','Converted','Rejected','Withdrawn'].map(x=>`<option>${x}</option>`).join('')}</select></label></div><div class="table-wrap"><table><thead><tr><th>Candidate</th><th>Joining date</th><th>Status</th><th>Invitation</th><th></th></tr></thead><tbody id="join-rows"></tbody></table></div><div class="actions"><button data-previous ${offset===0?'disabled':''}>Previous</button><span>${overview.total?offset+1:0} - ${Math.min(offset+overview.rows.length,overview.total)} of ${overview.total}</span><button data-next ${offset+overview.rows.length>=overview.total?'disabled':''}>Next</button></div></section>`);
    host.find('#join-search').val(query);host.find('#join-filter').val(selectedStatus);
    const rows=()=>{const data=overview.rows;host.find('#join-rows').html(data.map(x=>`<tr><td><strong>${esc(x.candidate_name)}</strong><br><span class="small muted">${esc(x.email)}</span></td><td>${esc(x.joining_date)}</td><td><span class="badge">${esc(x.status)}</span></td><td>${x.revoked?'Closed / revoked':esc(x.delivery_status)}${x.expires_on?`<br><small>Expires ${esc(String(x.expires_on).slice(0,16))}</small>`:''}</td><td><button class="secondary open-app" data-name="${esc(x.name)}">Review</button></td></tr>`).join('')||'<tr><td colspan="5">No applications match. Create an invitation to get started.</td></tr>');host.find('.open-app').on('click',function(){run(()=>open(this.dataset.name));});};
    host.find('#join-search').on('change',e=>{query=e.target.value;offset=0;run(dashboard);});host.find('#join-filter').on('change',e=>{selectedStatus=e.target.value;offset=0;run(dashboard);});host.find('[data-previous]').on('click',()=>{offset=Math.max(0,offset-25);run(dashboard);});host.find('[data-next]').on('click',()=>{offset+=25;run(dashboard);});rows();bind();
    // Keep the list usable while ClamAV loads its signature database.
    const scannerNotice=host.find('#join-scanner-status');
    call('scanner_status').then(result=>{
      if(result.required===false||result.ready)scannerNotice.remove();
      else scannerNotice.text('Document scanner is unavailable. Uploads are blocked until ClamAV is configured.');
    }).catch(()=>scannerNotice.text('Could not check upload settings. Refresh to retry.'));
  }
  async function open(name){app=await call('get_application',{name});detail();}
  function detail() {
    clearPreviews();
    const editable=!['Converted','Rejected','Withdrawn'].includes(app.status);
    host.html(`<div class="eyebrow">Joining application</div><h1>${esc(app.candidate_name)}</h1><p class="muted">${esc(app.email)} · ${esc(app.category)} · Joining ${esc(app.joining_date)}</p><span class="badge">${esc(app.status)}</span><div class="actions">${btn('All applications','refresh')}${editable?btn('Send / resend invitation','send')+btn('Revoke link','revoke'):''}${['Submitted','Resubmitted'].includes(app.status)?btn('Start review','start',false):''}${app.status==='Under Review'?btn('Request corrections','corrections')+btn('Approve application','approve',false):''}${app.status==='Approved'?btn('Withdraw approval','withdraw_approval')+(overview.manage?btn('Create / link Employee','convert',false):''):''}${editable?btn('Reject','reject'):''}${overview.manage&&editable?btn('Assign reviewer','assign'):''}${app.employee?`<a class="button" href="/app/employee/${encodeURIComponent(app.employee)}">Open Employee</a>`:''}</div>${app.feedback?`<div class="notice">Candidate feedback: ${esc(app.feedback)}</div>`:''}<div class="notice">Invitation email: <strong>${esc(app.delivery_status)}</strong>${['Failed','Queue missing'].includes(app.delivery_status)?' ? Ask the email administrator to review the queue before resending.':''}</div><section class="card"><h2>Submitted information</h2><div class="grid">${Object.entries(overview.fields).map(([key,label])=>`<div><strong>${esc(label)}</strong><p>${esc(Array.isArray(app.details[key])?app.details[key].map(row=>Object.entries(row).map(([field,value])=>field.replaceAll('_',' ')+': '+value).join(', ')).join('; '):(app.details[key]||'Not provided'))}</p></div>`).join('')}</div></section><section class="card"><h2>Document review</h2><p class="muted">Mandatory approval items must be verified before conversion. Joining-day items remain visibly outstanding.</p>${app.documents.map(d=>`<article class="doc"><div class="doc-head"><div><h3>${esc(d.label)}</h3><small>${d.required?'Required':'If applicable'} · ${esc(d.stage)}</small></div><span class="badge ${['Verified','Waived','Not Applicable'].includes(d.status)?'good':''}">${esc(d.status)}</span></div>${d.reason?`<p>Review: ${esc(d.reason)}</p>`:''}${d.candidate_reason?`<div class="notice">Candidate explanation: ${esc(d.candidate_reason)}</div>`:''}${d.verified_by?`<p class="small muted">Reviewed by ${esc(d.verified_by)} · ${esc(d.verified_on)}</p>`:''}<div class="actions">${overview.manage&&['Draft','Changes Requested'].includes(app.status)&&d.waivable&&d.candidate_reason&&!(['Verified','Waived','Not Applicable'].includes(d.status))?['waive','not_applicable'].map(a=>`<button class="secondary item-action" data-code="${d.code}" data-command="${a}">${a==='waive'?'Approve exception':'Mark not applicable'}</button>`).join(''):''}${d.versions.map((v,i)=>`<button class="secondary preview-document" data-code="${d.code}" data-version="${i}" aria-expanded="false">Preview ${i===d.versions.length-1?'latest':'version '+(i+1)}</button><button class="secondary download" data-code="${d.code}" data-version="${i}">Download ${i===d.versions.length-1?'latest':'version '+(i+1)}</button>`).join('')}${['Under Review','Approved','Converted'].includes(app.status)?d.code==='physical_photos'?`<button class="secondary item-action" data-code="${d.code}" data-command="photos">Received ${d.received_count||0}/4 — update</button>`:(app.status==='Under Review'||d.stage==='Joining'||d.correction_pending)?['verify','reject_item',...(overview.manage&&d.waivable?['waive','not_applicable']:[])].map(a=>`<button class="secondary item-action" data-code="${d.code}" data-command="${a}">${({verify:'Verify',reject_item:'Reject evidence',waive:'Waive',not_applicable:'Not applicable'})[a]}</button>`).join(''):'':''}</div>${['Under Review','Approved','Converted'].includes(app.status)&&(app.status==='Under Review'||d.stage==='Joining'||d.correction_pending)&&d.code!=='physical_photos'&&!['Verified','Waived','Not Applicable'].includes(d.status)?`<label class="small">Collect document securely<input type="file" accept=".pdf,.png,.jpg,.jpeg" data-hr-upload="${d.code}"></label>`:''}</article>`).join('')}</section><section class="card"><details><summary>Activity history (${app.events.length} recent events)</summary>${app.events.map(e=>`<p><strong>${esc(e.action)}</strong> · ${esc(e.actor)} · ${esc(String(e.creation).slice(0,16))}${e.reason?`<br>${esc(e.reason)}`:''}</p>`).join('')}</details></section>`);
    if (app.assigned_checklist) {
      const panel = $('<section class="card" style="padding:16px;margin-top:16px">').appendTo(host);
      $('<h4>').text('Assigned checklist · ' + app.assigned_checklist).appendTo(panel);
      for (const item of app.agreements || []) {
        const line = $('<details style="padding:10px 0">').appendTo(panel);
        $('<summary>').text(item.text.title + ' · ' + item.text.version_label +
          (item.signed ? ' · Signed by ' + item.signed.name + ' on ' + item.signed.at : ' · Pending')).appendTo(line);
        $('<p style="white-space:pre-wrap;overflow-wrap:anywhere">').text(item.text.body).appendTo(line);
        $('<p>').text(item.text.consent).appendTo(line);
        if (item.signed) $('<button class="btn btn-default btn-sm">Download signed record</button>').appendTo(line).on('click', () => {
          const a = document.createElement('a');
          a.href = URL.createObjectURL(new Blob([item.receipt], {type:'text/html;charset=UTF-8'}));
          a.download = 'signed-' + item.digest.slice(0,12) + '.html';
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        });
      }
    }
    bind();
    host.find('.item-action').on('click',function(){const el=this;const fields=el.dataset.command==='photos'?[{fieldname:'value',label:'Physical photographs received (0–4)',fieldtype:'Int',reqd:1}]:el.dataset.command==='verify'?[]:[{fieldname:'reason',label:'Reason / correction instructions',fieldtype:'Small Text',reqd:1}];if(fields.length)frappe.prompt(fields,v=>run(()=>review(el.dataset.command,{code:el.dataset.code,...v})),'Document review');else run(()=>review(el.dataset.command,{code:el.dataset.code}));});
    host.find('[data-hr-upload]').on('change',function(){run(()=>uploadDocument(this));});
    host.find('.preview-document').on('click',async function(){
      const button=this, article=$(button).closest('.doc');
      const existing=article.find('.document-preview');
      if(existing.length && existing.attr('data-version')===button.dataset.version){
        const url=existing.data('object-url');if(url){URL.revokeObjectURL(url);previewURLs.delete(url);}
        existing.remove();button.setAttribute('aria-expanded','false');return;
      }
      const previousURL=existing.data('object-url');if(previousURL){URL.revokeObjectURL(previousURL);previewURLs.delete(previousURL);}
      existing.remove();article.find('.preview-document').attr('aria-expanded','false');
      const panel=$('<div class="document-preview" role="region" aria-label="Document preview"></div>').attr('data-version',button.dataset.version);
      panel.text('Loading secure preview...');article.find('.actions').first().before(panel);
      button.disabled=true;button.setAttribute('aria-expanded','true');
      const current=app, item=current.documents.find(d=>d.code===button.dataset.code);
      try{
        const res=await fetch('/api/method/sr_hrms.services.joining.download',{method:'POST',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':frappe.csrf_token},body:JSON.stringify({name:current.name,code:button.dataset.code,version:button.dataset.version})});
        if(!res.ok)throw new Error('Preview could not load. Refresh and check your access.');
        const filename=item.versions[Number(button.dataset.version)].filename;
        const ext=filename.split('.').pop().toLowerCase();
        const type=({pdf:'application/pdf',png:'image/png',jpg:'image/jpeg',jpeg:'image/jpeg'})[ext];
        if(!type)throw new Error('This document type cannot be previewed.');
        const data=await res.arrayBuffer();
        if(!panel[0].isConnected)return;
        const url=URL.createObjectURL(new Blob([data],{type}));previewURLs.add(url);panel.data('object-url',url).empty();
        $('<p class="small"></p>').text(filename).appendTo(panel);
        const media=document.createElement(ext==='pdf'?'iframe':'img');
        media.src=url;media.style.width='100%';media.style.border='0';
        if(ext==='pdf'){media.title='PDF preview: '+item.label;media.style.height='650px';}
        else{media.alt='Document preview: '+item.label;media.style.maxHeight='650px';media.style.objectFit='contain';}
        panel.append(media);
        if(ext==='pdf')$('<p class="small muted"></p>').text('Use the PDF controls to zoom or change pages. If your browser cannot display PDFs, use Download.').appendTo(panel);
      }catch(error){panel.text(error.message);}finally{button.disabled=false;}
    });
    host.find('.download').on('click',async function(){const res=await fetch('/api/method/sr_hrms.services.joining.download',{method:'POST',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':frappe.csrf_token},body:JSON.stringify({name:app.name,code:this.dataset.code,version:this.dataset.version})});if(!res.ok){frappe.msgprint('Download failed. Refresh and retry.');return;}const url=URL.createObjectURL(await res.blob());const a=document.createElement('a');a.href=url;a.download='joining-document';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
  }
  async function review(action,extra={}){app=await call('review',{name:app.name,revision:app.revision,action,...extra});detail();}
  function bind(){host.find('[data-action]').on('click',function(){const action=this.dataset.action;
    if(action==='refresh')return run(dashboard);
    if(action==='settings')return frappe.set_route('Form','Joining Settings');
    if(action==='templates')return frappe.set_route('List','Joining Checklist Template');
    if(action==='new')return create();
    if(action==='send')return frappe.confirm('Send a joining invitation to this candidate? Resending invalidates previous links.',()=>run(async()=>{app=await call('send_invitation',{name:app.name,revision:app.revision});detail();frappe.show_alert('Invitation queued. Check Email Queue for delivery.');}));
    if(action==='convert')return run(conversion);
    if(action==='assign')return frappe.prompt([{fieldname:'value',label:'HR reviewer',fieldtype:'Link',options:'User',reqd:1}],v=>run(()=>review(action,v)),'Assign reviewer');
    if(['corrections','reject','withdraw_approval','revoke'].includes(action))return frappe.prompt([{fieldname:'reason',label:'Reason',fieldtype:'Small Text',reqd:1}],v=>run(()=>review(action,v)),'Review action');
    return run(()=>review(action));
  });}
  function create(){frappe.prompt([
    {fieldname:'candidate_name',label:'Candidate name',fieldtype:'Data',reqd:1},
    {fieldname:'email',label:'Candidate email',fieldtype:'Data',options:'Email',reqd:1},
    {fieldname:'joining_date',label:'Proposed joining date',fieldtype:'Date',reqd:1},
    {fieldname:'category',label:'Candidate category',fieldtype:'Select',options:'Fresher\nExperienced',default:'Fresher'},
    {fieldname:'department',label:'Department',fieldtype:'Link',options:'Department'},
    {fieldname:'designation',label:'Designation',fieldtype:'Link',options:'Designation'},
    {fieldname:'reviewer',label:'Assigned HR reviewer',fieldtype:'Link',options:'User',default:frappe.session.user,reqd:1},
    {fieldname:'template',label:'Checklist template',fieldtype:'Select',options:overview.templates.map(t=>t.name).join('\n'),default:overview.templates[0]?.name,reqd:1}
  ],v=>run(async()=>{app=await call('create_invitation',{values:JSON.stringify(v)});detail();}),'New joining invitation','Create draft');}
  async function conversion(){
    const preview=await call('conversion_preview',{name:app.name});
    let comparedEmployee=null,comparison=null;
    const dialog=new frappe.ui.Dialog({title:'Create / link Employee',fields:[
    {fieldname:'notice',fieldtype:'HTML',options:`<p>${esc(preview.note)}</p>${preview.matches.length?'<p>Possible existing employees: '+preview.matches.map(x=>esc(x.name+' — '+x.employee_name)).join(', ')+'</p>':''}`},
    {fieldname:'conversion_mode',label:'Action',fieldtype:'Select',options:'Create new Employee\nLink existing Employee',default:'Create new Employee',reqd:1},
    {fieldname:'employee_code',label:'Employee ID',fieldtype:'Data',description:'Enter the unique company Employee ID for this new employee, for example BUO-001.',depends_on:'eval:doc.conversion_mode === "Create new Employee"',mandatory_depends_on:'eval:doc.conversion_mode === "Create new Employee"'},
    {fieldname:'existing_employee',label:'Existing Employee ID / name',fieldtype:'Link',options:'Employee',description:'Search by Employee ID or name. Review differences before linking.',depends_on:'eval:doc.conversion_mode === "Link existing Employee"',mandatory_depends_on:'eval:doc.conversion_mode === "Link existing Employee"',get_query:()=>({query:'sr_hrms.api.employee_search.search'})},
    {fieldname:'comparison',fieldtype:'HTML',depends_on:'eval:doc.conversion_mode === "Link existing Employee"'}
    ],primary_action_label:'Confirm',primary_action:async values=>{
      const linking=values.conversion_mode==='Link existing Employee';
      const selection=linking?{existing_employee:values.existing_employee}:{employee_code:(values.employee_code||'').trim()};
      if(!(linking?selection.existing_employee:selection.employee_code)){
        frappe.msgprint(linking?'Select the existing Employee ID / name.':'Enter an Employee ID before creating the employee.');return;
      }
      dialog.disable_primary_action();
      try {await run(async()=>{
        if(linking&&comparedEmployee!==values.existing_employee){
          comparison=await call('conversion_preview',{name:app.name,existing_employee:values.existing_employee});
          comparedEmployee=values.existing_employee;
          dialog.fields_dict.comparison.$wrapper.html('<p>Blank fields will be filled automatically. Review each difference, then click Confirm again.</p>'+(comparison.conflicts.length?`<table class="table"><thead><tr><th>Field</th><th>Employee</th><th>Candidate</th><th>Use</th></tr></thead><tbody>${comparison.conflicts.map(row=>`<tr><td>${esc(row.label)}</td><td>${esc(row.current)}</td><td>${esc(row.candidate)}</td><td><select class="form-control" data-merge-field="${esc(row.field)}"><option value="keep">Existing value</option><option value="replace">Candidate value</option></select></td></tr>`).join('')}</tbody></table>`:'<p>No conflicting details.</p>'));
          return;
        }
        if(linking){
          selection.employee_modified=comparison.employee_modified;
          selection.overwrite_fields=dialog.fields_dict.comparison.$wrapper.find('[data-merge-field]').toArray().filter(el=>el.value==='replace').map(el=>el.dataset.mergeField);
        }
        app=await call('convert',{name:app.name,revision:app.revision,...selection});
        dialog.hide();detail();frappe.show_alert(linking?'Existing Employee linked.':'Employee created. Complete remaining onboarding setup.');
      });} finally {dialog.enable_primary_action();}
    }});
    dialog.show();
  }
  wrapper.clear_joining_previews = clearPreviews;
  wrapper.refresh_joining = () => run(async()=>{await dashboard();const name=new URLSearchParams(location.search).get('application');if(name)await open(name);});
  wrapper.refresh_joining();
};

frappe.pages['joining'].on_page_show = function(wrapper) {
  // Frappe retains page instances when navigating to settings and back.
  // Reload readiness instead of showing the settings captured on first visit.
  if (wrapper.joining_was_shown && wrapper.refresh_joining) wrapper.refresh_joining();
  wrapper.joining_was_shown = true;
};

frappe.pages['joining'].on_page_hide = function(wrapper) {
  wrapper.clear_joining_previews?.();
};
