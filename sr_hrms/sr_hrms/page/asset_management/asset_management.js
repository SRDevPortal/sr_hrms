frappe.pages['asset-management'].on_page_load = function(wrapper) {
  const page=frappe.ui.make_app_page({parent:wrapper,title:'Assets',single_column:true});
  if(!document.getElementById('asset-custody-css')) $('<link>',{id:'asset-custody-css',rel:'stylesheet',href:'/assets/sr_hrms/css/assets.css?v=1'}).appendTo(document.head);
  const root=$('<div class="am-workspace">').appendTo(page.main), esc=v=>frappe.utils.escape_html(String(v??''));
  const api=async(method,args={})=>(await frappe.call({method:'sr_hrms.services.assets.'+method,args})).message;
  const button=(label,action,primary=false)=>`<button class="btn ${primary?'btn-primary':'btn-default'}" data-action="${action}">${esc(label)}</button>`;
  const badge=s=>`<span class="am-badge am-${String(s).toLowerCase().replaceAll(' ','-')}">${esc(s)}</span>`;
  let info,current,seq=0;
  function dialog(title,fields,action,label='Save'){
    const d=new frappe.ui.Dialog({title,fields,size:'large',primary_action_label:label,primary_action:async v=>{
      d.get_primary_btn().prop('disabled',true);
      try{await action(v);d.hide();}finally{d.get_primary_btn().prop('disabled',false);}
    }});d.show();return d;
  }
  async function home(){
    const token=++seq;root.html('<div class="am-empty">Loading assets…</div>');
    try{info=await api('overview');if(token!==seq)return;current=null;
      const rows=info.assets;
      root.html(`<header class="am-heading"><div><span class="am-eyebrow">PEOPLE & EQUIPMENT</span><h1>${info.is_hr?'Asset workspace':'My assets'}</h1><p>${info.is_hr?'Know who has what. Keep every handover and return accountable.':'Review your equipment, confirm receipt and report anything that needs attention.'}</p></div><div class="am-actions">${info.is_hr?'<a class="btn btn-default" href="/app/exit-clearance">Exit approvals</a>'+button('Settings','settings')+button('Register asset','new',true):''}</div></header>
      <div class="am-stats">${(info.is_hr?[['Total assets',rows.length],['Available',rows.filter(x=>x.status==='Available').length],['Assigned',rows.filter(x=>x.status==='Assigned').length],['Needs attention',rows.filter(x=>x.overdue||x.has_issue||['Maintenance','Lost'].includes(x.status)||x.acknowledgement==='Mismatch reported').length]]:[['In your custody',rows.length],['Awaiting receipt',rows.filter(x=>x.acknowledgement==='Pending').length],['Overdue',rows.filter(x=>x.overdue).length]]).map(([l,n])=>`<div><span>${l}</span><strong>${n}</strong></div>`).join('')}</div>
      <section class="am-panel"><div class="am-toolbar"><h2>${info.is_hr?'Equipment register':'Assigned equipment'}</h2><input class="form-control am-search" placeholder="Search tag, name, serial or employee" aria-label="Search assets"><select class="form-control am-filter" aria-label="Asset status"><option value="">All statuses</option>${['Available','Assigned','Maintenance','Lost','Retired'].map(s=>`<option>${s}</option>`).join('')}</select></div><div class="am-register"></div></section>`);
      function render(){const q=root.find('.am-search').val().toLowerCase(),status=root.find('.am-filter').val();
        const list=rows.filter(x=>(!status||status===x.status)&&[x.tag,x.title,x.serial_number,x.employee_name,x.employee].join(' ').toLowerCase().includes(q));
        root.find('.am-register').html(list.length?`<div class="am-table-wrap"><table><thead><tr><th>Asset</th><th>Custody</th><th>Status</th><th>Condition</th><th>Return due</th><th></th></tr></thead><tbody>${list.map(x=>`<tr><td><strong>${esc(x.title)}</strong><small>${esc(x.tag)} · ${esc(x.category)}</small></td><td>${esc(x.employee_name||'In storage')}<small>${esc(x.employee||x.location)}</small></td><td>${badge(x.status)}${x.has_issue?'<small class="am-warning">Issue reported</small>':''}${x.acknowledgement?`<small>${esc(x.acknowledgement)}</small>`:''}</td><td>${esc(x.condition)}</td><td>${esc(x.expected_return||'—')}${x.overdue?'<small class="am-warning">Overdue</small>':''}</td><td><button class="btn btn-default" data-open="${esc(x.name)}" aria-label="Open ${esc(x.tag)}">View</button></td></tr>`).join('')}</tbody></table></div>`:`<div class="am-empty"><span class="am-empty-icon">◇</span><h3>${rows.length?'No matching assets':info.is_hr?'Your asset register starts here':'No assets assigned yet'}</h3><p>${rows.length?'Try another search or status.':info.is_hr?'Register a laptop, phone or other reusable item, then hand it over to an employee.':'Equipment assigned by HR will appear here.'}</p>${!rows.length&&info.is_hr?button('Register first asset','new',true):''}</div>`);
      }root.find('.am-search').on('input',render);root.find('.am-filter').on('change',render);render();
    }catch(e){root.html('<div class="am-empty"><h3>Unable to load assets</h3><p>Please retry or contact HR if access is unavailable.</p>'+button('Retry','home')+'</div>');throw e;}
  }
  async function open(name){
    const token=++seq,a=await api('get',{name});if(token!==seq)return;current=a;
    const d=a.details,c=d.current||{},manager=info.is_hr;
    const actions=[];
    if(manager){
      if(a.status==='Available')actions.push(button('Edit details','edit'),button('Assign to employee','assign',true),button('Send for repair','maintenance'),button('Mark lost','lost'),button('Retire asset','retire'));
      if(['Assigned','Lost'].includes(a.status)&&c.employee)actions.push(button('Receive return','return',true));
      if(a.status==='Assigned')actions.push(button('Mark lost','lost'));
      if(c.issue)actions.push(button('Resolve issue','resolve'));
      if(info.settings.email_notifications&&c.recipient&&c.delivery&&!['Queued','Not Sent','Sending','Sent'].includes(c.delivery)&&a.status==='Assigned')actions.push(button('Retry email','resend'));
      if((d.return_exceptions||[]).length)actions.push(button('Resolve return exception','resolve_return'));
      if(a.status==='Maintenance')actions.push(button('Complete repair','repair_complete',true),button('Retire asset','retire'));
      if(a.status==='Lost'&&!a.employee)actions.push(button('Record recovery','recover'),button('Retire asset','retire'));
    }else if(a.status==='Assigned'){
      if(c.acknowledgement==='Pending')actions.push(button('Acknowledge receipt','acknowledge',true),button('Report mismatch','mismatch'));
      else if(!c.issue)actions.push(button('Report an issue','report_issue'));
    }
    const kv=(label,value)=>`<div><dt>${esc(label)}</dt><dd>${esc(value||'—')}</dd></div>`;
    root.html(`<header class="am-heading"><div><button class="am-back" data-action="home">← ${manager?'Asset register':'My assets'}</button><span class="am-eyebrow">${esc(a.tag)} · ${esc(a.category)}</span><h1>${esc(a.title)}</h1><div class="am-inline">${badge(a.status)}${a.overdue?badge('Overdue'):''}</div></div></header>
      <div class="am-detail-grid"><div><section class="am-panel am-pad"><h2>Asset details</h2>${d.photo?`<button class="am-photo-button" data-action="photo" aria-label="Preview asset photo"><img class="am-photo" src="${esc(d.photo)}" alt="${esc(a.title)}"><small>Click to enlarge</small></button>`:''}<dl class="am-kv">${kv('Asset tag',a.tag)}${kv('Category',a.category)}${kv('Brand / model',d.model)}${kv('Serial number',a.serial_number)}${kv('Condition',a.condition)}${kv('Location',a.location)}${manager?kv('Responsible department',d.department)+kv('Purchase date',d.purchase_date)+kv('Warranty until',d.warranty_until)+kv('Invoice reference',d.invoice_reference)+kv('ERPNext accounting reference',d.erpnext_asset):''}</dl><h3>Accessory checklist</h3><div class="am-chips">${(d.accessories||[]).length?d.accessories.map(x=>`<span>${esc(x)}</span>`).join(''):'<p>No accessories recorded.</p>'}</div>${manager&&d.notes?`<h3>HR notes</h3><p class="am-pre">${esc(d.notes)}</p>`:''}</section>
      ${manager?`<section class="am-panel am-pad"><h2>Activity timeline</h2><ol class="am-timeline">${(d.history||[]).slice().reverse().map(x=>`<li><strong>${esc(x.action)}</strong><small>${esc(x.at)} · ${esc(x.actor)}</small>${x.note?`<p>${esc(x.note)}</p>`:''}</li>`).join('')}</ol></section><section class="am-panel am-pad"><h2>Previous handovers</h2>${(d.assignments||[]).length?d.assignments.slice().reverse().map(x=>`<details class="am-history"><summary>${esc(x.employee_name)} · ${esc(x.handover_date)} → ${esc(x.returned.date)}</summary><p>${esc(x.employee)} · ${esc(x.acknowledgement)}</p><p>Returned: ${esc(x.returned.condition)} · ${esc(x.returned.note||'No exceptions')}</p><p>Missing accessories: ${esc(x.returned.missing.join(', ')||'None')}</p>${x.returned.resolution?`<p>Resolution: ${esc(x.returned.resolution.outcome)} ? ${esc(x.returned.resolution.note)} ? ${esc(x.returned.resolution.by)}</p>`:''}</details>`).join(''):'<p>No completed handovers yet.</p>'}</section>`:''}</div>
      <aside><section class="am-panel am-pad am-custody"><span class="am-eyebrow">CURRENT CUSTODY</span><h2>${esc(c.employee_name||'Company storage')}</h2>${c.employee?`<p>${esc(c.employee)}</p>${badge(c.acknowledgement)}<dl class="am-kv am-one">${kv('Handover date',c.handover_date)}${kv('Expected return',c.expected_return||'Not scheduled')}${kv('Handover condition',c.condition)}</dl>${c.note?`<p class="am-pre">${esc(c.note)}</p>`:''}${manager?`<div class="am-help">${esc(c.delivery||'')}<br>${esc(c.recipient||'No linked employee login')}</div>`:''}`:`<p>${esc(a.location)}</p><p>${a.status==='Available'?'Ready for the next handover.':a.status==='Maintenance'?'Complete repair and verify accessories before reassignment.':a.status==='Retired'?'This item is no longer available for issue.':'Record recovery before reassignment.'}</p>`}
      ${c.issue?`<div class="am-issue"><strong>Open issue</strong><p>${esc(c.issue.note)}</p></div>`:''}<div class="am-help">${manager&&(d.return_exceptions||[]).length?esc(d.return_exceptions.length)+' unresolved return exception(s). Employee clearance remains pending, even after repair.':''}</div><div class="am-stack">${actions.join('')}</div></section>${manager?'<div class="am-help">This workspace tracks employee custody. Accounting values and depreciation remain in ERPNext.</div>':''}</aside></div>`);
  }
  async function edit(){
    const a=current||{},v={...a,...(a.details||{}),accessories:(a.details?.accessories||[]).join('\n')};
    const fields=[{fieldtype:'Section Break',label:'Identity'},
      {fieldname:'tag',fieldtype:'Data',label:'Asset tag',reqd:1,description:'Unique physical label, e.g. LAP-001'},
      {fieldname:'title',fieldtype:'Data',label:'Asset name',reqd:1},
      {fieldname:'category',fieldtype:'Select',label:'Category',options:info.settings.categories.map(x=>x.category).join('\n'),reqd:1},
      {fieldname:'model',fieldtype:'Data',label:'Brand / model'},
      {fieldname:'serial_number',fieldtype:'Data',label:'Serial number'},
      {fieldtype:'Section Break',label:'Condition & storage'},
      {fieldname:'condition',fieldtype:'Select',label:'Condition',options:'New\nGood\nFair',default:'Good',reqd:1},
      {fieldname:'location',fieldtype:'Data',label:'Storage location',reqd:1},
      {fieldname:'department',fieldtype:'Data',label:'Responsible department'},
      {fieldname:'accessories',fieldtype:'Small Text',label:'Accessory checklist',description:'One accessory per line. Recorded with each handover.'},
      {fieldname:'photo',fieldtype:'Long Text',hidden:1},
      {fieldtype:'HTML',options:'<label>Asset photo (optional)</label><input class="am-photo-input" type="file" accept="image/png,image/jpeg"><small>PNG/JPEG · up to 500 KB · 4 megapixels</small><button type="button" class="btn btn-default am-remove-photo">Remove photo</button><p class="am-photo-status"></p>'},
      {fieldtype:'Section Break',label:'References (optional)'},
      {fieldname:'erpnext_asset',fieldtype:'Data',label:'Existing ERPNext Asset ID',description:'Optional accounting reference. No depreciation or accounting entries are created here.'},
      {fieldname:'purchase_date',fieldtype:'Date',label:'Purchase date'},
      {fieldname:'warranty_until',fieldtype:'Date',label:'Warranty until'},
      {fieldname:'invoice_reference',fieldtype:'Data',label:'Invoice reference'},
      {fieldname:'notes',fieldtype:'Small Text',label:'HR notes',description:'Visible to HR and Admin only.'}];
    fields.forEach(f=>{if(f.fieldname&&v[f.fieldname]!=null)f.default=v[f.fieldname];});
    const d=dialog(a.name?'Edit asset':'Register asset',fields,async values=>{const result=await api('save_asset',{values,name:a.name,revision:a.revision});await open(result.name);},a.name?'Save changes':'Register asset');
    let previousDefaults='';
    d.fields_dict.category.df.onchange=()=>{const next=info.settings.categories.find(x=>x.category===d.get_value('category'))?.accessories||'';if(!a.name&&(!d.get_value('accessories')||d.get_value('accessories')===previousDefaults))d.set_value('accessories',next);previousDefaults=next;};
    if(!a.name)d.fields_dict.category.df.onchange();
    d.$wrapper.on('change','.am-photo-input',e=>{const f=e.target.files[0];if(!f)return;if(f.size>500000||!['image/jpeg','image/png'].includes(f.type)){frappe.msgprint('Choose a PNG/JPEG below 500 KB.');return;}const r=new FileReader();r.onload=()=>{d.set_value('photo',r.result);d.$wrapper.find('.am-photo-status').text(f.name+' ready to save');};r.readAsDataURL(f);});
    d.$wrapper.on('click','.am-remove-photo',()=>{d.set_value('photo','');d.$wrapper.find('.am-photo-status').text('Photo removed. Save to apply.');});
  }
  function configure(){
    const s=info.settings;
    dialog('Asset settings',[
      {fieldtype:'HTML',options:'<p>Changes apply to future handovers. Existing acknowledgement requirements remain unchanged.</p>'},
      {fieldname:'acknowledgement_required',fieldtype:'Check',label:'Require employee receipt acknowledgement',default:s.acknowledgement_required},
      {fieldname:'email_notifications',fieldtype:'Check',label:'Email employees on handover',default:s.email_notifications},
      {fieldname:'backdate_days',fieldtype:'Int',label:'Allow handovers / returns up to this many days ago',default:s.backdate_days,reqd:1},
      {fieldname:'categories',fieldtype:'Table',label:'Categories & default accessories',in_place_edit:true,reqd:1,data:s.categories,fields:[{fieldname:'category',fieldtype:'Data',label:'Category',reqd:1,in_list_view:1},{fieldname:'accessories',fieldtype:'Small Text',label:'Accessories (one per line)',in_list_view:1}]}
    ],async values=>{await api('save_settings',{values,revision:s.revision});await home();});
  }
  async function action(which){
    if(which==='home')return home();if(which==='new'){current=null;return edit();}if(which==='edit')return edit();if(which==='settings')return configure();
    if(which==='photo')return dialog('Asset photo',[{fieldtype:'HTML',options:`<img style="max-width:100%;height:auto" src="${esc(current.details.photo)}" alt="${esc(current.title)}">`}],async()=>{},'Close');
    const a=current,c=a.details.current||{},note={fieldname:'note',fieldtype:'Small Text',label:'Notes',reqd:1};
    const fieldsets={
      assign:[{fieldtype:'HTML',options:`<p>Handover <strong>${esc(a.title)} (${esc(a.tag)})</strong> with ${esc((a.details.accessories||[]).join(', ')||'no accessories')}. It will become unavailable immediately.</p>`},
        {fieldname:'employee',fieldtype:'Link',options:'Employee',label:'Employee',reqd:1,get_query:()=>({query:'sr_hrms.api.employee_search.search',filters:{active_only:1}}),description:'Search by name or employee code. Only active employees are eligible; complete onboarding and activation first.'},
        {fieldname:'handover_date',fieldtype:'Date',label:'Actual handover date',default:frappe.datetime.get_today(),reqd:1},
        {fieldname:'expected_return',fieldtype:'Date',label:'Expected return date (optional)'},{...note,reqd:0}],
      return:[{fieldtype:'HTML',options:`<p>Verify all accessories: <strong>${esc((c.accessories||[]).join(', ')||'None listed')}</strong>.</p>`},
        {fieldname:'return_date',fieldtype:'Date',label:'Actual return date',default:frappe.datetime.get_today(),reqd:1},
        {fieldname:'condition',fieldtype:'Select',label:'Return condition',options:'Good\nFair\nDamaged\nNew',reqd:1},
        {fieldname:'location',fieldtype:'Data',label:'Received at location',default:a.location,reqd:1},
        {fieldname:'missing_accessories',fieldtype:'Small Text',label:'Missing accessories',description:'Copy the missing checklist items, one per line. Leave empty if all received.'},
        {...note,reqd:0,description:'Required for damage or missing accessories. Such returns go to Maintenance.'}],
      acknowledge:[{fieldtype:'HTML',options:`<p>${esc(a.title)} · ${esc(a.tag)}<br>Condition: ${esc(c.condition)}<br>Accessories: ${esc((c.accessories||[]).join(', ')||'None')}</p>`},{fieldname:'consent',fieldtype:'Check',label:'I received this asset and all listed accessories in the stated condition.',reqd:1}],
      mismatch:[{...note,label:'What does not match?'}],report_issue:[{...note,label:'Describe the problem'}],resolve:[{...note,label:'Resolution and agreed next step'}],
      resolve_return:[{fieldname:'return_index',fieldtype:'Select',label:'Return exception',options:(a.details.return_exceptions||[]).map(x=>({value:String(x.index),label:x.employee_name+' ? '+(x.missing.join(', ')||x.condition)})),reqd:1},{fieldname:'outcome',fieldtype:'Select',label:'Resolution',options:'Recovered / repaired\nWaived by HR',reqd:1},{...note,label:'Evidence / reason for clearance',description:'This records HR clearance only. No payroll deduction is created.'}],maintenance:[{...note,label:'Reason for repair'}],repair_complete:[{fieldname:'condition',fieldtype:'Select',label:'Condition after repair',options:'Good\nFair\nNew',default:'Good',reqd:1},{...note,label:'Repair details and accessory verification'}],lost:[{...note,label:'Loss details'}],retire:[{...note,label:'Retirement reason'}],recover:[{...note,label:'Recovery details'}],
      resend:[{fieldtype:'HTML',options:'<p>Retry the handover email to the original linked employee login. Email must be enabled in settings.</p>'}]
    };
    const titles={resolve_return:'Resolve return exception',assign:'Confirm handover',return:'Receive return',acknowledge:'Acknowledge receipt',mismatch:'Report mismatch',report_issue:'Report an issue',resolve:'Resolve issue',maintenance:'Send for repair',repair_complete:'Complete repair',lost:'Mark asset lost',retire:'Retire asset',recover:'Record recovery',resend:'Retry notification'};
    dialog(titles[which],fieldsets[which],async values=>{await api('act',{name:a.name,revision:a.revision,action:which,values});await open(a.name);},titles[which]);
  }
  root.on('click','[data-open]',async e=>open(e.currentTarget.dataset.open));
  root.on('click','[data-action]',async e=>{const b=$(e.currentTarget);b.prop('disabled',true);try{await action(e.currentTarget.dataset.action);}finally{b.prop('disabled',false);}});
  home().then(()=>{const name=new URLSearchParams(location.search).get('asset');if(name)open(name);});
};
