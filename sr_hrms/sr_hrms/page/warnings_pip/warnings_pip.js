frappe.pages['warnings-pip'].on_page_load = function(wrapper) {
  const page=frappe.ui.make_app_page({parent:wrapper,title:__('Warnings & PIP'),single_column:true});
  const host=$('<div class="performance-workspace"></div>').appendTo(page.body);
  if(!document.getElementById('performance-styles')){
    $('<link>',{id:'performance-styles',rel:'stylesheet',href:'/assets/sr_hrms/css/performance.css?v=20261026-3'}).appendTo(document.head);
  }
  const content=$('<div>').appendTo(host),esc=v=>frappe.utils.escape_html(String(v??''));
  const api='sr_hrms.services.performance.';
  let overview, current, previewUrl, loadVersion=0;
  const call=async(method,args={})=>(await frappe.call({method:api+method,args,type:['overview','get','download'].includes(method)?'GET':'POST'})).message;
  const run=async fn=>{try{await fn();}catch(e){if(!e?._server_messages&&!e?.responseJSON?._server_messages)frappe.msgprint(__('Unable to complete the action. Refresh and try again.'));}};
  const button=(action,label)=>`<button class="btn btn-default btn-sm ${['new-pip','issue','submit','approve','review','acknowledge'].includes(action)?'pc-primary':''} ${['withdraw','cancel','not_met'].includes(action)?'pc-danger':''}" data-action="${action}">${esc(label)}</button>`;
  const badge=status=>`<span class="pc-badge" data-status="${esc(status)}">${esc(status)}</span>`;
  const initials=name=>esc((name||'?').trim().split(/\s+/).slice(0,2).map(s=>s[0]).join('').toUpperCase());
  const date=value=>value?esc(frappe.datetime.str_to_user(String(value).slice(0,10))):'Not scheduled';
  const field=(fieldname,label,fieldtype='Data',extra={})=>({fieldname,label,fieldtype,...extra});
  const release=()=>{if(previewUrl){URL.revokeObjectURL(previewUrl);previewUrl=null;}};
  function dialog(title,fields,submit,label='Save'){
    const d=new frappe.ui.Dialog({title,fields,primary_action_label:label,primary_action:async values=>{
      d.get_primary_btn().prop('disabled',true);
      try{await submit(values);d.hide();}catch(e){if(!e?._server_messages&&!e?.responseJSON?._server_messages)frappe.msgprint(__('Action failed. Review your entries and try again.'));}
      finally{d.get_primary_btn().prop('disabled',false);}
    }});d.$wrapper.addClass('pc-dialog');d.show();return d;
  }
  async function list(){
    release();current=null;overview=await call('overview');
    const metrics=[
      ['Open warnings',overview.rows.filter(r=>r.kind==='Warning'&&['Issued','Acknowledged'].includes(r.status)).length,'Issued and awaiting resolution','attention'],
      ['Active plans',overview.rows.filter(r=>r.status==='Active').length,'Improvement in progress','active'],
      ['Awaiting approval',overview.rows.filter(r=>r.status==='Pending Approval').length,'PIPs ready for HR review',''],
      ['Overdue reviews',overview.rows.filter(r=>r.review_overdue).length,'Reviews that need attention','attention']
    ];
    content.html(`<header class="pc-hero"><div><span class="pc-eyebrow">People development</span><h2>${overview.hr?'Warnings & improvement plans':'My warnings & improvement plans'}</h2><p>${overview.hr?'A clear record of concerns, support and progress. Keep every next step in view.':'Review your records, understand expectations and share your response.'}</p></div><div class="pc-toolbar">${overview.hr?button('new-warning','New warning')+button('new-pip','New PIP'):''}</div></header><section class="pc-metrics" aria-label="Record summary">${metrics.map(([label,count,help,tone])=>`<div class="pc-metric ${tone}"><label>${label}</label><strong>${count}</strong><span>${help}</span></div>`).join('')}</section><section class="pc-card"><div class="pc-results-caption"><h3>All records <span class="pc-muted" id="pc-count"></span></h3><div class="pc-toolbar">${button('refresh','Refresh')}${overview.hr?button('settings','Settings'):''}</div></div><div class="pc-filters"><label class="pc-search">Search records<input class="form-control" id="pc-search" placeholder="Search by employee, title or record ID"></label><label>Record type<select class="form-control" id="pc-kind"><option value="">All types</option><option>Warning</option><option>PIP</option></select></label><label>Status<select class="form-control" id="pc-status"><option value="">All statuses</option>${[...new Set(overview.rows.map(r=>r.status))].map(s=>`<option>${esc(s)}</option>`).join('')}</select></label></div><div class="pc-table"><table><thead><tr><th>Employee & record</th><th>Type</th><th>Status</th><th>Next step</th><th></th></tr></thead><tbody></tbody></table></div></section>`);
    if(overview.hr && overview.settings.reminders && overview.settings.scheduler_paused){
      content.find('.pc-metrics').after('<div class="pc-banner">Automatic reminders are paused. You can still review due dates and take action here.</div>');
    }
    function rows(){
      const q=content.find('#pc-search').val().toLowerCase(),kind=content.find('#pc-kind').val(),status=content.find('#pc-status').val();
      const selected=overview.rows.filter(r=>(!kind||r.kind===kind)&&(!status||r.status===status)&&`${r.employee_name} ${r.employee} ${r.title} ${r.name}`.toLowerCase().includes(q));
      content.find('#pc-count').text(`(${selected.length})`);
      content.find('tbody').html(selected.map(r=>{
        const next=r.kind==='Warning'?(r.status==='Draft'?'Prepare and issue':r.status==='Issued'?'Awaiting acknowledgement':r.status==='Acknowledged'?'Review employee response':'No action pending'):(r.status==='Draft'?'Prepare for approval':r.status==='Pending Approval'?'HR approval required':r.status==='Active'?'Review: '+date(r.next_review):'Plan closed');
        return `<tr><td><div class="pc-person"><span class="pc-avatar" aria-hidden="true">${initials(r.employee_name)}</span><div><strong>${esc(r.employee_name)}</strong><span class="pc-record-title">${esc(r.title)}</span><small class="pc-muted">${esc(r.employee)}</small></div></div></td><td data-label="Type"><span class="pc-type">${esc(r.kind==='PIP'?'Improvement plan':'Warning')}</span></td><td data-label="Status">${badge(r.status)}</td><td data-label="Next step">${next}${r.kind==='PIP'&&r.end_date?`<br><small class="pc-muted">Ends ${date(r.end_date)}</small>`:''}${r.review_overdue?'<div class="pc-overdue">Review overdue</div>':''}${r.end_overdue?'<div class="pc-overdue">Final assessment due</div>':''}</td><td><button class="btn btn-default btn-sm pc-open" data-name="${esc(r.name)}" aria-label="Open ${esc(r.title)}">Open record &rarr;</button></td></tr>`;
      }).join('')||'<tr><td colspan="5"><div class="pc-empty"><strong>No records to show</strong>Try another filter, or create a warning or improvement plan to get started.</div></td></tr>');
      content.find('.pc-open').on('click',function(){run(()=>open(this.dataset.name));});
    }
    content.find('#pc-search').val(new URLSearchParams(location.search).get('employee')||'').on('input',rows);content.find('#pc-kind,#pc-status').on('change',rows);rows();bind();
  }
  async function open(name){
    const version=++loadVersion;
    content.find('button').prop('disabled',true);
    let result;
    try{result=await call('get',{name});}catch(e){content.find('button').prop('disabled',false);throw e;}
    if(version!==loadVersion)return;
    release();current=result;const c=current,d=c.details;
    const actions=[button('back','Back to records'),button('reload','Refresh')];
    if(c.role==='hr'){
      if(c.status==='Draft'){actions.push(button('edit','Edit draft'),button('upload','Add supporting document'),button(c.kind==='Warning'?'issue':'submit',c.kind==='Warning'?'Issue warning':'Submit for HR approval'));}
      if(c.status==='Pending Approval')actions.push(button('approve','Approve & activate'),button('return','Return to draft'));
      if(c.kind==='Warning'&&['Issued','Acknowledged'].includes(c.status))actions.push(button('close','Close warning'),button('withdraw','Withdraw warning'));
      if(c.kind==='Warning'&&['Issued','Acknowledged','Closed'].includes(c.status))actions.push(button('from-warning','Create PIP'));
      if(c.kind==='PIP'&&c.status==='Active')actions.push(button('extend','Extend plan'),button('complete','Complete successfully'),button('not_met','Goals not met'));
      if(c.kind==='PIP'&&!['Completed','Not Met','Cancelled'].includes(c.status))actions.push(button('cancel','Cancel plan'));
      actions.push(button('note','Add HR-only note'));
    }
    if(['hr','manager'].includes(c.role)&&c.kind==='PIP'&&c.status==='Active')actions.push(button('review','Record review'));
    if(c.is_employee&&['Issued','Acknowledged','Active'].includes(c.status)){
      if(!d.acknowledged_on)actions.push(button('acknowledge','Acknowledge receipt'));
      actions.push(button('respond','Add my response'));
    }
    const primaryKey=c.is_employee&&!d.acknowledged_on&&['Issued','Active'].includes(c.status)?'acknowledge':c.status==='Draft'?(c.kind==='Warning'?'issue':'submit'):c.status==='Pending Approval'?'approve':c.kind==='PIP'&&c.status==='Active'?'review':null;
    const primary=actions.find(x=>primaryKey&&x.includes(`data-action="${primaryKey}"`))||'';
    const secondary=actions.filter(x=>!x.includes('data-action="back"')&&!x.includes('data-action="reload"')&&x!==primary);
    const stages=c.kind==='Warning'?['Draft','Issued','Acknowledged','Resolved']:['Draft','HR approval','Active plan','Final outcome'];
    const stage=c.status==='Draft'?0:c.status==='Pending Approval'||c.status==='Issued'?1:c.status==='Active'||c.status==='Acknowledged'?2:3;
    const next=c.status==='Draft'?'Complete the details and supporting evidence. Nothing is shared with the employee until issue or approval.':c.status==='Pending Approval'?'HR should check the goals, support and dates before activating this plan.':c.status==='Issued'?'The employee can acknowledge receipt and add their response. HR can then review the next step.':c.status==='Acknowledged'?'Read the employee response and decide whether to close the warning or create an improvement plan.':c.status==='Active'?'Record progress against each goal. Use the final review to complete, extend or assess the plan.':'This record is closed. The outcome and history remain available for reference.';
    const latest=d.reviews?.at(-1),achieved=latest?latest.progress.filter(p=>p.status==='Achieved').length:0;
    const facts=c.kind==='PIP'?[["Assigned reviewer",c.manager],["Start date",date(c.start_date)],["End date",date(c.end_date)],["Next review",date(d.next_review)]]:[["Warning level",d.level],["Category",d.category],["Incident date",date(d.incident_date)]];
    content.html(`<div class="pc-backbar">${button('back','\u2190 Back to records')}${button('reload','Refresh')}</div><section class="pc-card"><div class="pc-detail-head"><div><span class="pc-eyebrow">${c.kind==='PIP'?'Performance improvement plan':'Employee warning'}</span><h2>${esc(c.title)}</h2><div class="pc-detail-meta"><span class="pc-avatar" aria-hidden="true">${initials(c.employee_name)}</span><strong>${esc(c.employee_name)}</strong><span>${esc(c.employee)}</span>${badge(c.status)}</div></div><div class="pc-toolbar">${primary}</div></div><ol class="pc-stepper" aria-label="Workflow progress" ${stage===3?'hidden':' '}>${stages.map((s,i)=>`<li class="${i<stage?'done':i===stage?'current':''}" ${i===stage?'aria-current="step"':''}>${i+1}. ${s}</li>`).join('')}</ol><div class="pc-next"><strong>${stage===3?'Outcome recorded':'Next step'}</strong>${next}</div>${c.review_overdue?'<p class="pc-overdue">Review overdue. Record progress or update the review schedule.</p>':''}${c.end_overdue?'<p class="pc-overdue">The end date has passed. A final HR assessment is pending.</p>':''}</section>
    <div class="pc-detail-layout"><main>
    <section class="pc-card"><h3>Concern & expectations</h3><p class="pc-text">${esc(d.reason)}</p></section>
    ${c.kind==='PIP'?`<section class="pc-card"><div class="pc-results-caption"><h3>Improvement goals</h3><span class="pc-muted">${achieved} of ${d.goals.length} achieved</span></div><div class="pc-progress" role="progressbar" aria-label="Goals achieved" aria-valuemin="0" aria-valuemax="${d.goals.length}" aria-valuenow="${achieved}"><span style="width:${Math.round(achieved/d.goals.length*100)}%"></span></div>${d.goals.map(g=>{const p=latest?.progress.find(x=>x.id===g.id);return `<article class="pc-goal"><div class="pc-goal-head"><h4>${esc(g.id)}. ${esc(g.goal)}</h4>${badge(p?.status||'Not reviewed')}</div><p class="pc-text"><strong>Success measure</strong><br>${esc(g.target)}</p></article>`;}).join('')}<div class="pc-support"><h4>Training & support</h4><p class="pc-text">${esc(d.support)}</p></div></section>`:''}
    <section class="pc-card"><h3>Supporting documents <span class="pc-muted">(${(d.files||[]).length})</span></h3><p class="pc-muted">Shared with the employee after the warning is issued or the plan is approved.</p>${(d.files||[]).map(f=>`<button class="btn btn-default pc-file" data-id="${esc(f.id)}">Preview ${esc(f.label)} &rarr;</button>`).join('')||'<p class="pc-muted">No documents attached.</p>'}<div id="pc-preview"></div></section>
    ${c.kind==='PIP'?`<section class="pc-card"><h3>Review history <span class="pc-muted">(${(d.reviews||[]).length})</span>${(d.reviews||[]).length?'':'<p class="pc-muted">No reviews yet. The assigned reviewer or HR can record progress once the plan is active.</p>'}${[...(d.reviews||[])].reverse().map(r=>`<article class="pc-goal"><h4>Review &middot; ${date(r.review_date)}</h4><p class="pc-muted">${esc(r.actor)}</p><p class="pc-text">${esc(r.note)}</p>${r.progress.map(p=>`<p class="pc-text"><strong>Goal ${esc(p.id)}</strong> ${badge(p.status)}<br>${esc(p.evidence)}</p>`).join('')}</article>`).join('')}</section>`:''}
    <section class="pc-card"><h3>History & employee responses</h3>${[...(d.history||[])].reverse().map(h=>`<div class="pc-history"><strong>${esc(h.action)}${h.internal?' <span class="pc-muted">&middot; HR only</span>':''}</strong><small>${esc(String(h.at).slice(0,16))} &middot; ${esc(h.actor)}</small>${h.note?`<p class="pc-text">${esc(h.note)}</p>`:''}</div>`).join('')}</section></main>
    <aside class="pc-side"><section class="pc-card"><h3>Record details</h3><dl class="pc-facts">${facts.map(([label,value])=>`<div><dt>${label}</dt><dd>${label.includes('date')||label==='Next review'?value:esc(value||'Not assigned')}</dd></div>`).join('')}<div><dt>Record ID</dt><dd>${esc(c.name)}</dd></div></dl></section>
    <section class="pc-card"><h3>Employee acknowledgement</h3>${badge(d.acknowledged_on?'Acknowledged':'Pending')}<p class="pc-muted">${d.acknowledged_on?'Received on '+esc(String(d.acknowledged_on).slice(0,16)):'Available to the employee after issue or approval.'}</p><p class="pc-muted">Acknowledgement confirms receipt, not agreement.</p></section>
    ${c.role==='hr'?`<section class="pc-card"><h3>Email delivery</h3><dl class="pc-facts"><div><dt>Employee notification address</dt><dd>${esc(c.recipient_email||'No enabled employee login linked')}</dd></div>${d.last_email?`<div><dt>${esc(d.last_email.event)}</dt><dd>${esc(d.last_email.status)}</dd></div><div><dt>Last updated</dt><dd>${esc(String(d.last_email.at).slice(0,16))}</dd></div>`:'<div><dd>No email event recorded.</dd></div>'}</dl></section>`:''}
    ${secondary.length?`<section class="pc-card"><h3>Record actions</h3><div class="pc-toolbar">${secondary.join('')}</div></section>`:''}
    ${c.role==='hr'?`<section class="pc-card pc-private"><h3>HR-only notes</h3><p class="pc-muted">Visible only to HR and administrators.</p><p class="pc-text">${esc(d.internal_notes||'No draft notes added.')}</p></section>`:''}</aside></div>`);
    bind();content.find('.pc-file').on('click',function(){run(async()=>{
      const id=this.dataset.id;release();
      const response=await fetch('/api/method/'+api+'download?'+new URLSearchParams({name:c.name,file_id:id}),{credentials:'same-origin'});
      if(!response.ok)throw new Error('Document unavailable');
      const blob=await response.blob();previewUrl=URL.createObjectURL(blob);
      const item=d.files.find(f=>f.id===id);const pdf=item.label.toLowerCase().endsWith('.pdf');
      content.find('#pc-preview').html(`<h4>${esc(item.label)}</h4>${pdf?`<iframe title="Document preview" src="${previewUrl}"></iframe>`:`<img alt="${esc(item.label)}" src="${previewUrl}">`}`);
    });});
  }
  function draft(kind,source=null,edit=false){
    const c=edit?current:null,d=c?.details||{},s=overview.settings;
    const fields=[field('kind','Type','Data',{default:kind,read_only:1}),field('employee','Employee','Link',{options:'Employee',reqd:1,default:c?.employee||source?.employee,get_query:()=>({query:'sr_hrms.api.employee_search.search'}),read_only:!!c||!!source}),field('title','Title','Data',{reqd:1,default:c?.title||''}),field('reason','Concern / reason','Small Text',{reqd:1,default:d.reason||source?.details.reason||''}),field('internal_notes','HR-only notes','Small Text',{default:d.internal_notes||''})];
    if(kind==='Warning')fields.push(field('level','Warning level','Select',{options:['Verbal discussion recorded','Written warning','Final warning'],reqd:1,default:d.level||'Written warning'}),field('category','Category','Select',{options:s.categories,reqd:1,default:d.category||s.categories[0]}),field('incident_date','Incident date','Date',{reqd:1,default:d.incident_date||frappe.datetime.get_today()}));
    else fields.push(field('manager','Assigned reviewer','Link',{options:'User',reqd:1,default:c?.manager}),field('warning','Related warning','Data',{read_only:1,default:c?.warning||source?.name||''}),field('start_date','Start date','Date',{reqd:1,default:c?.start_date||frappe.datetime.get_today()}),field('end_date','End date','Date',{reqd:1,default:c?.end_date||frappe.datetime.add_days(frappe.datetime.get_today(),s.default_days)}),field('next_review','First / next review','Date',{reqd:1,default:d.next_review||frappe.datetime.add_days(frappe.datetime.get_today(),s.review_days)}),field('support','Training / support','Small Text',{reqd:1,default:d.support||''}),field('goals','Measurable goals','Table',{reqd:1,in_place_edit:true,data:d.goals||[],fields:[field('goal','Goal','Data',{reqd:1,in_list_view:1}),field('target','Measurable target','Data',{reqd:1,in_list_view:1})]}));
    fields.find(f=>f.fieldname==='kind').hidden=1;
    fields.unshift(field('intro','','HTML',{options:`<div class="pc-form-intro"><strong>${kind==='Warning'?'Document a concern clearly':'Build a practical improvement plan'}</strong><br>${kind==='Warning'?'Save a private draft first. Review the details and employee notification address before issuing.':'Define measurable outcomes, agree the support available and set a review schedule. HR approval is required before sharing.'}</div>`}),field('employee_section','Employee & context','Section Break'));
    const privateField=fields.splice(fields.findIndex(f=>f.fieldname==='internal_notes'),1)[0];
    const section=(before,name,label)=>fields.splice(fields.findIndex(f=>f.fieldname===before),0,field(name,label,'Section Break'));
    if(kind==='Warning')section('level','warning_section','Warning details');
    else{
      section('manager','owner_section','Ownership & schedule');
      section('support','goals_section','Improvement goals & support');
      fields.find(f=>f.fieldname==='goals').description='Add one row per goal. Write a specific target that can be checked at review.';
      fields.find(f=>f.fieldname==='support').description='Describe coaching, training or resources the company will provide.';
    }
    fields.push(field('private_section','Private HR notes','Section Break'),{...privateField,description:'Only HR and administrators can see these notes.'});
    dialog(edit?'Edit draft':kind==='Warning'?'New Warning':'New PIP',fields,async values=>{const r=await call('save_draft',{values:JSON.stringify(values),name:c?.name,revision:c?.revision});await open(r.name);},'Save draft');
  }
  function action(a){
    const c=current;
    if(a==='back'||a==='refresh')return list();
    if(a==='reload')return open(c.name);
    if(a==='new-warning')return draft('Warning');
    if(a==='new-pip')return draft('PIP');
    if(a==='edit')return draft(c.kind,null,true);
    if(a==='from-warning')return draft('PIP',c);
    if(a==='settings')return frappe.set_route('Form','Performance Settings');
    if(a==='upload'){
      const input=$('<input type="file" accept=".pdf,.png,.jpg,.jpeg">');input.on('change',async()=>{const f=input[0].files[0];if(!f)return;if(f.size>10*1024*1024)return frappe.msgprint('Maximum file size is 10 MB.');await run(async()=>{frappe.dom.freeze('Scanning supporting document…');try{const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(f);});const r=await call('upload',{name:c.name,revision:c.revision,filename:f.name,content:data});await open(r.name);}finally{frappe.dom.unfreeze();}});});input.click();return;
    }
    let fields=[];
    if(['return','close','withdraw','complete','not_met','cancel','note','respond','extend','review'].includes(a))fields.push(field('note',a==='note'?'HR-only note':a==='respond'?'Your response':'Reason / assessment','Small Text',{reqd:1}));
    if(a==='extend')fields.push(field('end_date','New end date','Date',{reqd:1}),field('next_review','Next review','Date',{reqd:1}));
    if(a==='review'){
      fields.push(field('review_date','Review date','Date',{reqd:1,default:frappe.datetime.get_today()}),field('next_review','Next review (leave blank for final review)','Date'));
      c.details.goals.forEach(g=>fields.push(field('heading_'+g.id,'','HTML',{options:`<h4>${esc(g.goal)}</h4><p>Target: ${esc(g.target)}</p>`}),field('status_'+g.id,'Progress','Select',{options:['Not started','In progress','Achieved','Not met'],reqd:1}),field('evidence_'+g.id,'Progress / evidence','Small Text',{reqd:1})));
    }
    if(!fields.length)fields=[field('confirm','','HTML',{options:`<p>${a==='acknowledge'?'Confirm you have received and read this record. This does not mean you agree with its contents.':'Confirm this action. The record will be saved in the audit history.'}</p>`})];
    const titles={issue:'Issue warning',submit:'Submit for HR approval',approve:'Approve & activate',return:'Return to draft',close:'Close warning',withdraw:'Withdraw warning',complete:'Complete successfully',not_met:'Goals not met',cancel:'Cancel plan',note:'Add HR-only note',respond:'Add my response',extend:'Extend plan',review:'Record review',acknowledge:'Acknowledge receipt'};
    fields.unshift(field('record_context','','HTML',{options:`<div class="pc-confirm-person"><strong>${esc(c.employee_name)}</strong><p>${esc(c.title)} &middot; ${esc(c.status)}</p>${c.role==='hr'&&['issue','approve','extend','close','complete','not_met','withdraw','cancel'].includes(a)?`<p>Employee notification address: <strong>${esc(c.recipient_email||'No enabled employee login linked')}</strong></p>${a==='approve'?`<p>Assigned reviewer: ${esc(c.manager)}</p>`:''}<p class="text-muted">Emails follow Performance Settings. Private notes and attachments are not included.</p>`:''}</div>`}));
    if(a==='review')fields.unshift(field('review_intro','','HTML',{options:'<div class="pc-form-intro">Assess every goal against its target. Add evidence and practical feedback before deciding the next step.</div>'}));
    dialog(titles[a],fields,async values=>{if(a==='review')values.progress=c.details.goals.map(g=>({id:g.id,status:values['status_'+g.id],evidence:values['evidence_'+g.id]}));const r=await call('act',{name:c.name,revision:c.revision,action:a,values:JSON.stringify(values)});await open(r.name);},titles[a]);
  }
  function bind(){content.find('[data-action]').on('click',function(){run(()=>action(this.dataset.action));});}
  wrapper.performance_load=async()=>{overview=await call('overview');const name=new URLSearchParams(location.search).get('case');await(name?open(name):list());};
};
frappe.pages['warnings-pip'].on_page_show=function(wrapper){if(wrapper.performance_load)wrapper.performance_load().catch(()=>{});};
