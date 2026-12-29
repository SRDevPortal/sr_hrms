frappe.pages['appointment-letters'].on_page_load = function(wrapper) {
  const page = frappe.ui.make_app_page({parent:wrapper,title:'Appointment Letters',single_column:true});
  if (!document.getElementById('appointment-styles')) $('<link>',{id:'appointment-styles',rel:'stylesheet',href:'/assets/sr_hrms/css/appointments.css?v=fields1'}).appendTo(document.head);
  const root = $('<div class="al-workspace">').appendTo(page.main);
  const esc = v => frappe.utils.escape_html(String(v ?? ''));
  const api = async (method,args={}) => (await frappe.call({method:'sr_hrms.services.appointments.'+method,args,type:'POST'})).message;
  let overview, current, sequence=0, pdfDoc, pdfPage=1, pdfZoom=1;
  let deadlineTimer, deadlineRefreshing=false, responseDialog;
  function closeResponseDialog(){
    const d=responseDialog;responseDialog=null;if(!d)return;
    d.get_primary_btn().prop('disabled',true);
    d.$wrapper.one('shown.bs.modal',()=>d.hide());d.hide();
  }
  function clearDeadline(){clearTimeout(deadlineTimer);deadlineTimer=null;}
  function watchDeadline(){
    clearDeadline();
    if(!current||current.status!=='Awaiting Employee'||!current.expires_at||current.expired)return;
    const seconds=Number(current.deadline_remaining_seconds);
    deadlineTimer=setTimeout(()=>refreshDeadline(),Math.max(100,Math.min(60000,Number.isFinite(seconds)?seconds*1000:60000)));
  }
  async function refreshDeadline(){
    if(deadlineRefreshing||!current||current.status!=='Awaiting Employee'||!root.is(':visible'))return;
    const name=current.name;deadlineRefreshing=true;
    try {
      const fresh=await api('get',{name});
      if(current?.name!==name)return;
      if(fresh.expired||fresh.status!=='Awaiting Employee'){
        closeResponseDialog();
        await open(name);
      }else{current=fresh;root.find('[data-action="acknowledge"],[data-action="decline"]').prop('disabled',false);watchDeadline();}
    }catch(error){
      // Recheck after connectivity recovers; server authorization is always final.
      closeResponseDialog();
      root.find('[data-action="acknowledge"],[data-action="decline"]').prop('disabled',true);
      deadlineTimer=setTimeout(()=>refreshDeadline(),10000);
    }finally{deadlineRefreshing=false;}
  }
  window.addEventListener('focus',()=>refreshDeadline());
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshDeadline();});
  async function respond(kind,values){
    const name=current.name;
    try {
      const fresh=await api('get',{name});
      if(fresh.expired||fresh.status!=='Awaiting Employee'){
        closeResponseDialog();await open(name);
        frappe.msgprint('This invitation is no longer available for acceptance. Contact HR for a new letter.');return;
      }
      await api('act',{name,revision:current.revision,action:kind,...values});await open(name);
    }catch(error){await refreshDeadline();if(!current||current.expired||current.status!=='Awaiting Employee')return;throw error;}
  }
  const btn = (label,action,primary=false) => `<button class="btn ${primary?'btn-primary':'btn-default'}" data-action="${action}">${esc(label)}</button>`;
  const badge = s => `<span class="al-badge ${s==='Completed'?'complete':''}">${esc(s)}</span>`;
  const salaryDefaults=()=>({currency:'INR',notes:'',rows:[{group:'Earnings',label:'Basic',monthly:0},{group:'Earnings',label:'House Rent Allowance',monthly:0},{group:'Earnings',label:'Other allowance',monthly:0}]});
  function salaryFields(value, enabled=false){return [
    {fieldtype:'Section Break',label:'Salary breakup annexure'},
    {fieldname:'include_salary',fieldtype:'Check',label:'Include a separate salary breakup page',default:value?1:Number(enabled)},
    {fieldname:'salary_currency',fieldtype:'Link',options:'Currency',label:'Currency',default:value?.currency||'INR',depends_on:'eval:doc.include_salary'},
    {fieldname:'salary_rows',fieldtype:'Table',label:'Monthly salary components',description:'Add or remove components. On small screens, scroll the table sideways to edit amounts.',depends_on:'eval:doc.include_salary',in_place_edit:true,data:value?.rows||salaryDefaults().rows,fields:[
      {fieldname:'group',fieldtype:'Select',label:'Category',options:'Earnings\nEmployee deductions\nEmployer contributions',in_list_view:1,reqd:1,columns:3},
      {fieldname:'label',fieldtype:'Data',label:'Component',in_list_view:1,reqd:1,columns:4},
      {fieldname:'monthly',fieldtype:'Float',precision:2,label:'Monthly amount',in_list_view:1,reqd:1,columns:3}]},
    {fieldname:'salary_summary',fieldtype:'HTML'},
    {fieldname:'salary_notes',fieldtype:'Small Text',label:'Salary notes (optional)',default:value?.notes||'',depends_on:'eval:doc.include_salary'},
    {fieldtype:'HTML',options:'<small>Annual amounts equal 12 monthly payments. This illustration does not create payroll entries.</small>'}
  ];}
  function salaryValue(d){return d.get_value('include_salary')?{ctc_split:d.ctcSplit||0,currency:d.get_value('salary_currency'),rows:(d.get_value('salary_rows')||[]).map(r=>({group:r.group,label:r.label,monthly:r.monthly??0})),notes:d.get_value('salary_notes')}:null;}
  function setSalary(d,value){const v=value||salaryDefaults();d.ctcSplit=v.ctc_split||0;d.set_value('include_salary',value?1:0);d.set_value('salary_currency',v.currency);d.set_value('salary_notes',v.notes);d.fields_dict.salary_rows.df.data=JSON.parse(JSON.stringify(v.rows));d.fields_dict.salary_rows.refresh();salarySummary(d);}
  function salarySummary(d){const v=salaryValue(d);if(!v){d.fields_dict.salary_summary.$wrapper.empty();return;}const sum=g=>v.rows.filter(r=>r.group===g).reduce((a,r)=>a+Number(r.monthly||0),0);const gross=sum('Earnings')-(v.ctc_split?sum('Employer contributions'):0),deductions=sum('Employee deductions'),ctc=gross+sum('Employer contributions');d.fields_dict.salary_summary.$wrapper.html(`<div class="al-help" aria-live="polite">${v.ctc_split?'Earnings rows allocate the full CTC. Gross pay excludes the employer share.<br>':''}Monthly gross: <b>${esc(gross.toFixed(2))}</b> · Indicative net: <b>${esc((gross-deductions).toFixed(2))}</b> · CTC: <b>${esc(ctc.toFixed(2))}</b><br>Annual CTC: <b>${esc((ctc*12).toFixed(2))} ${esc(v.currency)}</b></div>`);}
  async function run(fn) { const controls=root.find('button:enabled,.al-pdf-zoom:enabled');controls.prop('disabled',true); try {await fn();} finally {controls.prop('disabled',false);} }
  function dialog(title,fields,action,label='Save') {
    const d = new frappe.ui.Dialog({title,fields,size:'large',primary_action_label:label,primary_action:async values=>{
      d.get_primary_btn().prop('disabled',true);
      try {await action(values);d.hide();} finally {d.get_primary_btn().prop('disabled',false);}
    }}); d.show(); return d;
  }
  async function home() {
    clearDeadline();closeResponseDialog();current=null;
    const token=++sequence; overview=await api('overview'); if(token!==sequence)return;
    current=null;
    const statusOf=x=>x.expired?'Expired':x.status;
    const filters=[['','All letters'],['Draft','Drafts'],['Pending Approval','Pending approval'],['Awaiting Employee','Awaiting employee'],['Completed','Completed']];
    const statuses=['Draft','Pending Approval','Awaiting Employee','Expired','Completed','Declined','Cancelled'];
    const counts=filters.map(([value,label])=>{
      const n=value?overview.letters.filter(x=>statusOf(x)===value).length:overview.letters.length;
      return `<button type="button" data-filter="${value}">${label}<span>${n}</span></button>`;
    }).join('');
    root.html(`<div class="al-library">
      <div class="al-intro"><div><h1>Appointment letters &amp; LOIs</h1>
        <p>${overview.is_hr?'Create letters, review drafts and track employee acceptance.':'Review your letters and respond to pending requests.'}</p></div>
        <div class="al-actions">${overview.is_hr?btn('Templates & settings','templates')+btn('Create letter','new',true):''}</div></div>
      <section class="al-panel">
        <nav aria-label="Letter status" class="al-status-bar">${counts}</nav>
        <div class="al-toolbar">
          <strong data-results aria-live="polite"></strong>
          <input class="form-control al-search" type="search" aria-label="Search letters" placeholder="Search employee, ID or reference">
          <select class="form-control al-filter" aria-label="Filter status"><option value="">All statuses</option>${statuses.map(s=>`<option>${s}</option>`).join('')}</select>
        </div><div class="al-register"></div>
      </section></div>`);
    const search=root.find('.al-search'),filter=root.find('.al-filter');
    function rows() {
      const q=search.val().trim().toLowerCase(),s=filter.val();
      const items=overview.letters.filter(x=>(!s||s===statusOf(x))&&`${x.employee_name} ${x.employee} ${x.name}`.toLowerCase().includes(q));
      root.find('[data-filter]').each((_,b)=>b.setAttribute('aria-pressed',String(b.dataset.filter===s)));
      root.find('[data-results]').text(items.length+(items.length===1?' letter':' letters'));
      const empty=q||s?'<h3>No matching letters</h3><button class="btn btn-default" data-reset>Clear filters</button>':
        `<h3>No letters yet</h3><p>${overview.is_hr?'Choose a company template to create your first letter.':'Letters will appear here when HR issues them.'}</p>`;
      root.find('.al-register').html(items.length?`<table><thead><tr><th>Employee</th><th>Reference</th><th>Status</th><th>Last activity</th><th></th></tr></thead><tbody>${items.map(x=>{
        const initials=String(x.employee_name||x.employee).trim().split(/\s+/).slice(0,2).map(w=>w[0]).join('').toUpperCase();
        const [day,time]=String(x.modified||'').split(' ');
        const date=day?frappe.datetime.str_to_user(day):'';
        return `<tr><td><div class="al-person"><span aria-hidden="true">${esc(initials)}</span><div><b>${esc(x.employee_name)}</b><small>${esc(x.employee)}</small></div></div></td>
          <td><code>${esc(x.name)}</code></td><td data-stage="${esc(statusOf(x))}">${badge(statusOf(x))}</td>
          <td>${esc(date)} <small>${esc((time||'').slice(0,5))}</small></td>
          <td><button class="btn btn-default" data-letter="${esc(x.name)}">Open letter →</button></td></tr>`;
      }).join('')}</tbody></table>`:`<div class="al-empty">${empty}</div>`);
    }
    root.find('.al-library').on('click','[data-reset],[data-filter]',function(){
      if(this.hasAttribute('data-reset'))search.val('');
      filter.val(this.dataset.filter||'');rows();
    });
    search.add(filter).on('input change',rows);rows();
  }
  async function templates() {
    if(!overview.templates.length)return editTemplate();
    const d=dialog('Company templates',[{fieldtype:'HTML',options:`<p>Templates control wording, branding, signatory and delivery. Issued letters keep their original version.</p>${overview.templates.map(t=>`<p><button class="btn btn-default" data-template="${esc(t.name)}">${esc(t.title)}</button> ${badge(t.approved_wording?'Approved wording':'Draft wording')}</p>`).join('')}`}],async()=>editTemplate(),'New template');
    d.$wrapper.on('click','[data-template]',async e=>{d.hide();await editTemplate(e.currentTarget.dataset.template);});
  }
  async function editTemplate(name) {
    await frappe.require('/assets/sr_hrms/js/appointment_fields.js');
    const t=name?await api('get_template',{name}):{body:overview.sample,policies:overview.sample_policies,policies_heading:'Employment policies',accent_color:'#166b65',expiry_days:30,signatory:frappe.session.user,font_size:14,page_size:'A4',letter_heading:'Appointment letter'};
    const defaults=await api('offer_options');
    const components=defaults.can_configure ? await api('offer_label_components') : [];
    const labels=new Map(Object.entries(t.offer_labels || {}));
    const heads=(await frappe.call({method:'sr_hrms.services.letterheads.listing'})).message;
    const fields=[{fieldtype:'HTML',options:'<a href="/app/letterhead-studio">Manage letterheads</a>'},{fieldname:'custom_letter_head',fieldtype:'Select',label:'Letterhead',options:[{value:'',label:'Company default / existing branding'},...heads.items.filter(x=>x.company===heads.company&&!x.disabled).map(x=>({value:x.name,label:x.brand}))]},{fieldtype:'Section Break',label:'Company identity'},
      {fieldname:'title',fieldtype:'Data',label:'Template name',reqd:1},
      {fieldname:'letter_kind',fieldtype:'Select',options:'Appointment Letter\nLetter of Intent',label:'Document type',reqd:1},
      {fieldname:'company_address',fieldtype:'Small Text',label:'Company address',reqd:1},
      {fieldname:'accent_color',fieldtype:'Color',label:'Brand color',reqd:1},
      {fieldname:'logo_data',fieldtype:'Long Text',hidden:1},
      {fieldname:'logo_upload',fieldtype:'HTML',options:'<label>Company logo</label><input type="file" accept="image/png,image/jpeg" class="al-logo-input"><button type="button" class="btn btn-default al-remove-logo">Remove logo</button><small class="al-logo-status">PNG or JPEG, up to 500 KB. Optional.</small>'},
      {fieldname:'letter_heading',fieldtype:'Data',label:'Letter heading',reqd:1},
      {fieldname:'footer_text',fieldtype:'Small Text',label:'Footer text'},
      {fieldname:'hide_employee_code',fieldtype:'Check',label:'Hide employee code on letter',default:0,description:'Hides the automatic code line. Does not change employee records or codes explicitly included in letter wording.'},
      {fieldname:'heading_alignment',fieldtype:'Select',label:'Appointment and salary heading alignment',options:'Left\nCenter\nRight',default:'Left'},
      {fieldname:'font_size',fieldtype:'Int',label:'Font size (10–18)',reqd:1},
      {fieldname:'page_size',fieldtype:'Select',options:'A4\nLetter',label:'Paper size',reqd:1},
      {fieldtype:'Section Break',label:'Template fields'},
      {fieldtype:'HTML',fieldname:'field_builder'},
      {fieldtype:'Section Break',label:'Letter wording'},
      {fieldtype:'HTML',options:`<div class="al-help">Use these placeholders in your wording. Values are filled from the letter details.<br>${overview.tokens.map(k=>`<code>{{${k}}}</code>`).join(' ')}</div>`},
      {fieldname:'body',fieldtype:'Code',label:'Editable letter wording',reqd:1},
      {fieldtype:'Section Break',label:'Additional terms, policies & joining documents'},
      {fieldname:'policies_heading',fieldtype:'Data',label:'Policies page heading'},
      {fieldname:'policies',fieldtype:'Code',label:'Policy wording (flows across pages)',description:'Use a heading and text for each policy, separated by a blank line. Leave empty for a single-section letter. Policies use one or two pages according to content; no blank policy page is forced. Longer content continues without clipping.'},
      ...salaryFields(t.salary_breakup,!name),
      {fieldname:'offer_structure',fieldtype:'Select',label:'Default automatic salary structure',
        description:'Leave blank for manual salary entry. Payroll rules are evaluated on the joining date.',
        read_only:!defaults.can_configure,depends_on:'eval:doc.letter_kind!=="Letter of Intent"',
        options:[{value:'',label:'Manual'},...defaults.structures.map(s=>({value:s.name,label:s.structure_name+' ('+s.currency+')'}))]},
      {fieldname:'offer_ctc_split',fieldtype:'Check',label:'Split CTC before calculating PF and ESIC',
        description:'Use the full CTC for the component split. Employer shares are included once.',
        read_only:!defaults.can_configure,depends_on:'eval:doc.offer_structure && doc.letter_kind!=="Letter of Intent"'},
      {fieldname:'letter_label_editor',fieldtype:'HTML',hidden:!defaults.can_configure,
        depends_on:'eval:doc.offer_structure && doc.letter_kind!=="Letter of Intent"'},
      {fieldtype:'Section Break',label:'Approval & delivery'},
      {fieldname:'signatory',fieldtype:'Link',options:'User',label:'Authorized HR / Admin signatory',reqd:1},
      {fieldname:'signatory_title',fieldtype:'Data',label:'Signatory designation',reqd:1},
      {fieldname:'signatory_display_name',fieldtype:'Data',label:'Printed signatory name'},
      {fieldname:'signature_position',fieldtype:'Select',label:'Company signature position',options:'Left\nCenter\nRight',default:'Left',
        description:'Left or right places the employee acknowledgement opposite. Center stacks the two signatures.'},
      {fieldname:'signature_section',fieldtype:'Select',label:'Signing section',options:'Default\nLetter\nLast section',default:'Default',
        description:'Default keeps the template layout. Last section places both signatures after any policies and salary annexure.'},
      {fieldname:'signatory_image',fieldtype:'Long Text',hidden:1},
      {fieldname:'signatory_upload',fieldtype:'HTML',options:'<label>Company signature / stamp</label><input type="file" accept="image/png,image/jpeg" class="al-signatory-input"><button type="button" class="btn btn-default al-remove-signatory">Remove artwork</button><small class="al-signatory-status">PNG or JPEG, up to 500 KB. Appears in the company signature box. Electronic approval is still required.</small>'},
      {fieldname:'expiry_days',fieldtype:'Int',label:'Employee signing window (days)',reqd:1,depends_on:'eval:doc.letter_kind!=="Letter of Intent"'},
      {fieldtype:'HTML',options:'<p>Letters of Intent expire exactly 24 hours after issue. Resending does not extend this deadline.</p>',depends_on:'eval:doc.letter_kind==="Letter of Intent"'},
      {fieldname:'email_notifications',fieldtype:'Check',label:'Email employee when letter is issued'},
      {fieldname:'approved_wording',fieldtype:'Check',label:'I confirm this wording is approved for use'},
      {fieldtype:'HTML',options:'<small>Signing method: authenticated login, explicit consent and typed electronic acknowledgement. No external e-sign provider is used.</small>'}];
    fields.forEach(f=>{if(f.fieldname&&t[f.fieldname]!==undefined)f.default=t[f.fieldname];if(f.fieldname==='letter_kind')f.default=t.letter_kind||'Appointment Letter';});
    const d=dialog(name?'Edit company template':'Create company template',fields,async v=>{v.letter_fields=customFields();v.salary_breakup=salaryValue(d);if(!defaults.can_configure){delete v.offer_structure;delete v.offer_ctc_split;}else{v.offer_labels=Object.fromEntries(labels);}await api('save_template',{values:v,name,revision:t.revision});overview=await api('overview');if(current)await open(current.name);frappe.show_alert({message:'Template saved',indicator:'green'});});
    if(defaults.can_configure){
      const editor=d.fields_dict.letter_label_editor.$wrapper;
      const drawLabels=()=>{
        editor.empty();
        const selected=d.get_value('offer_structure');
        if(!selected || d.get_value('letter_kind')==='Letter of Intent')return;
        $('<h5>').text('Salary labels on this letter').appendTo(editor);
        $('<p class="text-muted">').text('Leave blank to use the payroll name. Labels apply to this template wherever the same component is used.').appendTo(editor);
        const seen=new Set();
        function renderRows(target,rows){
          for(const row of rows){
            if(seen.has(row.component))continue;
            seen.add(row.component);
            const item=$('<label class="row align-items-center mb-2">').css('display','flex').appendTo(target);
            const name=$('<span class="col-sm-6">').css('overflow-wrap','anywhere').appendTo(item);
            $('<small class="text-muted d-block">').text(row.group).appendTo(name);
            $('<span>').text(row.label).appendTo(name);
            const box=$('<span class="col-sm-6">').appendTo(item);
            $('<input class="form-control" type="text" maxlength="100" placeholder="Letter label">')
              .val(labels.get(row.component)||'').on('input',function(){
                const value=this.value.trim();
                if(value)labels.set(row.component,value);
                else labels.delete(row.component);
              }).appendTo(box);
          }
        }
        renderRows(editor,components.filter(row=>row.structure===selected));
        const others=components.filter(row=>!seen.has(row.component));
        if(others.length){
          const more=$('<details>').appendTo(editor);
          $('<summary class="mb-2">').text('Components from other active structures').appendTo(more);
          renderRows(more,others);
        }
        for(const id of labels.keys()){
          if(seen.has(id))continue;
          const warning=$('<p class="text-muted">').text('Inactive component ? '+labels.get(id)+' ').appendTo(editor);
          $('<button type="button" class="btn btn-xs btn-default">').text('Remove label')
            .on('click',()=>{labels.delete(id);warning.remove();}).appendTo(warning);
        }
      };
      for(const field of ['offer_structure','letter_kind'])d.fields_dict[field].df.onchange=drawLabels;
      drawLabels();
    }
    const customFields=window.appointmentFields.builder(d,t);
    d.$wrapper.addClass('al-salary-template');salarySummary(d);d.$wrapper.on('input change click','.form-control,.grid-remove-rows,.grid-add-row',()=>setTimeout(()=>salarySummary(d),100));
    if(t.logo_data)d.$wrapper.find('.al-logo-status').text('A company logo is configured.');
    if(t.signatory_image)d.$wrapper.find('.al-signatory-status').text('Company signature artwork is configured.');
    d.$wrapper.on('change','.al-signatory-input',e=>{const f=e.target.files[0];if(!f)return;if(f.size>500000||!['image/png','image/jpeg'].includes(f.type)){frappe.msgprint('Choose a PNG or JPEG below 500 KB.');return;}const r=new FileReader();r.onload=()=>{d.set_value('signatory_image',r.result);d.$wrapper.find('.al-signatory-status').text('Artwork ready to save: '+f.name);};r.readAsDataURL(f);});
    d.$wrapper.on('click','.al-remove-signatory',()=>{d.set_value('signatory_image','');d.$wrapper.find('.al-signatory-status').text('Artwork removed. Save to apply.');});
    d.$wrapper.on('change','.al-logo-input',e=>{const f=e.target.files[0];if(!f)return;if(f.size>500000||!['image/png','image/jpeg'].includes(f.type)){frappe.msgprint('Choose a PNG or JPEG below 500 KB.');return;}const r=new FileReader();r.onload=()=>{d.set_value('logo_data',r.result);d.$wrapper.find('.al-logo-status').text('Logo ready to save: '+f.name);};r.readAsDataURL(f);});
    d.$wrapper.on('click','.al-remove-logo',()=>{d.set_value('logo_data','');d.$wrapper.find('.al-logo-status').text('Logo removed. Save to apply.');});
  }
  // Uploaded stationery reserves print margins. Fit the whole sheet to the iframe
  // instead of applying the compact plain-letter padding over its artwork.
  function fitLetterhead(doc) {
    const sheets=doc.querySelectorAll('body > .sheet');
    if(!Array.from(sheets).some(sheet=>sheet.style.backgroundImage))return false;
    const style=doc.createElement('style');
    style.textContent='body{margin:0;background:white}.sheet{width:210mm;max-width:210mm;margin:0 auto;box-shadow:none;box-sizing:border-box}';
    // Media queries resize the sandboxed document on expand, collapse and rotation.
    for(let width=800;width>=260;width-=20){
      style.textContent+=`@media screen and (max-width:${width}px){.sheet{zoom:${(width-38)/794}}}`;
    }
    doc.head.append(style);
    return true;
  }
  async function editor(letter) {
    if(!overview.templates.length){frappe.msgprint('Create a company template first.');return editTemplate();}
    const headOptions=(await frappe.call({method:'sr_hrms.services.letterheads.listing'})).message;
    // Keep the editor and offer API in sync even when the bench asset timestamp is unchanged.
    // Frappe detects the asset type from the final extension, including the query string.
    await frappe.require([
      '/assets/sr_hrms/js/appointment_fields.js',
      '/assets/sr_hrms/css/appointment_compose.css?editor=6.css',
      '/assets/sr_hrms/js/appointment_offer.js?editor=4.js',
    ]);
    const choices=await api('offer_options');
    const masterOptions=await api('editor_options');
    function masterChoices(key,current){
      const choices=[...new Set([...(masterOptions[key]||[]),...(current?[current]:[])])];
      return ['',...choices];
    }
    const fields=[{fieldname:'employee',fieldtype:'Data',label:'Employee',hidden:1,reqd:1,default:letter?.employee},
      {fieldname:'employee_picker',fieldtype:'HTML',options:'<label>Employee <span class="text-danger">*</span></label><input class="form-control al-employee-search" aria-label="Search employee by name or email" placeholder="Search by name or email" autocomplete="off"><div class="al-employee-results" role="listbox" aria-label="Employee search results"></div><small class="al-employee-help">Choose an employee from the search results.</small>'},
      {fieldname:'template',fieldtype:'Select',label:'Company template',reqd:1,options:overview.templates.map(t=>({value:t.name,label:t.title})),default:letter?.template||overview.templates[0].name},
      {fieldname:'letter_head',fieldtype:'Select',label:'Letterhead',default:letter?.letterhead_snapshot?.name||'',options:[{value:'',label:'Template / company default'},...headOptions.items.filter(h=>h.company===headOptions.company&&!h.disabled).map(h=>({value:h.name,label:h.brand}))]},
      {fieldtype:'Section Break',label:'Appointment details'}];
    overview.tokens.filter(k=>!['employee_name','employee_id','company'].includes(k)).forEach(k=>{
      const value=letter?.values?.[k];
      const field={fieldname:k,fieldtype:k.endsWith('_date')?'Date':k==='reporting_time'?'Time':'Data',label:({annual_ctc:'Annual CTC (with currency)',monthly_ctc:'Monthly CTC (with currency)',reporting_time:'Reporting time',work_location:'Work location / branch'}[k]||frappe.model.unscrub(k)),default:value};
      if(Object.prototype.hasOwnProperty.call(masterOptions,k)){
        field.fieldtype='Select';field.options=masterChoices(k,value);
        field.description=masterOptions[k].length?'':'No company master configured. Add it in HR Setup before selecting it here.';
      }
      fields.push(field);
    });
    fields.push(...salaryFields(letter?.salary_breakup,!letter),{fieldname:'salary_preset',fieldtype:'Select',label:'Copy salary defaults from a company template',options:[{value:'',label:'Manual entry'},...overview.templates.map(t=>({value:t.name,label:t.title}))],description:'Copies salary rows only. Your letter wording and policies stay unchanged.'},{fieldname:'load_salary_preset',fieldtype:'Button',label:'Load salary defaults'});
    fields.splice(fields.findIndex(f=>f.fieldname==='include_salary'),0,{fieldtype:'HTML',fieldname:'offer_panel'});
    root.html(`<div class="al-compose">
      <header class="ac-heading"><div><button type="button" data-close-editor>← ${letter?'Back to draft':'All letters'}</button>
        <h1>${letter?'Edit draft':'Create employment letter'}</h1></div>
        <div class="ac-actions"><button type="button" class="btn btn-default" data-open-preview disabled>Preview</button>
        <button type="button" class="btn btn-primary" data-save-draft disabled>Save draft</button></div></header>
      <div class="ac-layout"><div class="ac-edit-column">
        <nav class="ac-jump" aria-label="Go to section">
          <button type="button" data-section="0">Employee</button>
          <button type="button" data-section="1">Terms</button>
          <button type="button" data-section="2">Salary</button>
        </nav><div class="ac-form"></div></div>
        <dialog open aria-label="Document preview" class="ac-preview">
          <div class="ac-preview-title"><h2>Live preview</h2>
            <button type="button" data-expand>Expand</button></div>
          <div class="ac-pages" role="group" aria-label="Preview section">
            <button type="button" data-part="letter">Letter</button>
            <button type="button" data-part="policies" hidden>Policies</button>
            <button type="button" data-part="salary" hidden>Salary</button>
          </div>
          <small class="al-preview-state" role="status"></small>
          <div class="ac-empty"><strong>Choose an employee</strong><p>The letter will appear here as you fill in the details.</p>
            <button type="button" data-retry hidden>Retry preview</button></div>
          <iframe title="Live draft preview" sandbox=""></iframe>
        </dialog></div></div>`);
    const screen=root.find('.al-compose');
    window.scrollTo(0,0);
    const d=new frappe.ui.FieldGroup({fields,parent:screen.find('.ac-form'),no_submit_on_enter:true});
    d.make();
    const sections=screen.find('.ac-form .form-section').slice(0,3);
    const extra=window.appointmentFields.editor(sections.eq(1),letter);
    if(letter?.employee)extra.employee(await api('employee_defaults',{employee:letter.employee}));
    const jumps=screen.find('[data-section]');
    sections.each((i,node)=>{
      const title=['Employee & template','Appointment details','Salary annexure'][i];
      $('<h2 class="ac-section-title">').text(title).prepend($('<span>').text(i+1)).prependTo(node);
      $(node).children('.section-head').hide();
    });
    const trackSection=()=>{
      if(!screen.is(':visible'))return;
      const top=screen.find('.ac-jump')[0].getBoundingClientRect().bottom+28;
      let current=0;
      sections.each((i,node)=>{if(node.getBoundingClientRect().top<=top)current=i;});
      if(window.scrollY>0&&window.innerHeight+window.scrollY>=document.documentElement.scrollHeight-3)current=2;
      jumps.each((i,b)=>b.setAttribute('aria-current',i===current?'step':'false'));
    };
    jumps.on('click',function(){
      const target=sections[Number(this.dataset.section)];
      if(target){
        const next=this.dataset.section==='2'?'salary':'letter';
        screen.find('[data-part="'+next+'"]:not([hidden])').trigger('click');
        target.scrollIntoView({block:'start'});
        target.setAttribute('tabindex','-1');
        target.focus({preventScroll:true});
        jumps.attr('aria-current','false');this.setAttribute('aria-current','step');
      }
    });
    $(window).off('.appointmentSections').on('scroll.appointmentSections resize.appointmentSections',trackSection);
    screen.one('editor-close',()=>$(window).off('.appointmentSections'));
    trackSection();
    if(d.fields_dict.designation && frappe.model.can_create('Designation')){
      const designation=d.fields_dict.designation;
      const tools=$('<div class="ac-designation-actions"><a href="/app/designation" target="_blank" rel="noopener">+ Add designation ↗</a><button type="button">Refresh list</button></div>');
      designation.$wrapper.append(tools);
      tools.find('button').on('click',async function(){
        this.disabled=true;
        try{
          const fresh=await api('editor_options');
          masterOptions.designation=fresh.designation;
          d.set_df_property('designation','options',masterChoices('designation',d.get_value('designation')));
          frappe.show_alert({message:'Designation list refreshed',indicator:'green'});
        }finally{this.disabled=false;}
      });
    }
    d.ctcSplit=letter?.salary_breakup?.ctc_split||0;
    d.$wrapper=screen;
    const pane=screen.find('.ac-preview');
    const save=screen.find('[data-save-draft]');
    let saving=false,ready=false;
    const closeEditor=async()=>{
      if(saving)return;
      screen.trigger('editor-close');
      if(letter)await open(letter.name);else await home();
    };
    screen.find('[data-close-editor]').on('click',()=>{
      if(d.dirty)frappe.confirm('Leave without saving your changes?',closeEditor);
      else closeEditor();
    });
    save.on('click',async()=>{
      if(saving||!ready)return;
      const v=d.get_values(false,true);
      if(!v)return;
      v.salary_breakup=salaryValue(d);
      extra.collect(v);
      Object.assign(v,offer.payload());
      saving=true;save.prop('disabled',true).text('Saving…');
      try{
        const saved=await api('save_draft',{employee:v.employee,template:v.template,values:v,name:letter?.name,revision:letter?.revision});
        screen.trigger('editor-close');
        await open(saved.name);
        frappe.show_alert({message:'Draft saved',indicator:'green'});
      }finally{saving=false;save.prop('disabled',!ready).text('Save draft');}
    });
    salarySummary(d);
    d.fields_dict.load_salary_preset.$input.on('click',async()=>{const name=d.get_value('salary_preset');if(!name)return;const t=await api('get_template',{name});if(!t.salary_breakup){frappe.msgprint('This template has no salary defaults. Add them in Templates & settings.');return;}frappe.confirm('Replace the current salary rows with this template?',()=>{setSalary(d,t.salary_breakup);refreshPreview();});});
    let previewTimer, previewSequence=0, part='letter', pages={};
    const state=pane.find('.al-preview-state'),frame=pane.find('iframe')[0];
    const expand=pane.find('[data-expand]'),openPreview=screen.find('[data-open-preview]');
    const narrow=window.matchMedia('(max-width: 1150px)');
    function expandPreview(){
      if(pane[0].matches(':modal'))return;
      pane[0].close();
      pane[0].showModal();
      expand.text('Close preview').trigger('focus');
    }
    function collapsePreview(){
      pane[0].close();
      pane[0].show();
      expand.text('Expand');
      openPreview.trigger('focus');
    }
    expand.on('click',()=>pane[0].matches(':modal')?collapsePreview():expandPreview());
    pane.on('cancel',e=>{e.preventDefault();collapsePreview();});
    openPreview.on('click',()=>{expandPreview();refreshPreview();});
    pane.find('[data-retry]').on('click',()=>refreshPreview());
    function showPage(next){
      part=pages[next]?next:'letter';
      pane.find('[data-part]').each((_,button)=>{
        button.hidden=!pages[button.dataset.part];
        button.setAttribute('aria-pressed',String(button.dataset.part===part));
      });
      if(frame.srcdoc!==pages[part])frame.srcdoc=pages[part]||'';
    }
    pane.on('click','[data-part]',e=>showPage(e.currentTarget.dataset.part));
    function previewPages(html){
      const doc=new DOMParser().parseFromString(html,'text/html');
      const sheets=[...doc.querySelectorAll('body > .sheet')];
      if(!sheets.length)return {letter:html};
      const groups=sheets.map(el=>el.matches('.salary-annexure')?'salary':el.matches('.policies')?'policies':'letter');
      const style=doc.createElement('style');
      style.textContent='body{margin:0!important;background:white!important}.sheet{width:100%!important;max-width:100%!important;margin:0!important;box-shadow:none!important;min-height:0!important;padding:clamp(14px,4vw,36px)!important;box-sizing:border-box}table{width:100%;max-width:100%}td,th{overflow-wrap:anywhere}@media(max-width:520px){.sheet{font-size:13px!important}.sheet h1{font-size:24px}td,th{font-size:11px!important;padding:6px 3px!important}}';
      if(!fitLetterhead(doc))doc.head.append(style);
      const output={};
      for(const group of new Set(groups)){
        doc.body.replaceChildren(...sheets.filter((_,i)=>groups[i]===group));
        output[group]='<!doctype html>'+doc.documentElement.outerHTML;
      }
      return output;
    }
    function emptyPreview(title,description,retry=false){
      pages={};showPage('letter');
      pane.removeClass('has-document');
      pane.find('.ac-empty strong').text(title);
      pane.find('.ac-empty p').text(description);
      pane.find('[data-retry]').prop('hidden',!retry);
      state.text('');
    }
    function queuePreview(){
      clearTimeout(previewTimer);previewSequence++;
      previewTimer=setTimeout(refreshPreview,250);
    }
    async function refreshPreview(requested){
      clearTimeout(previewTimer);
      const n=++previewSequence;
      const v={};
      fields.filter(f=>f.fieldname).forEach(f=>v[f.fieldname]=d.get_value(f.fieldname));
      openPreview.prop('disabled',!v.template||!ready);
      save.prop('disabled',saving||!ready||!v.employee);
      if(!v.template||!ready){
        emptyPreview('Choose an employee and template','Select a search result to preview the letter.');
        return;
      }
      if(!pane.hasClass('has-document'))emptyPreview('Loading preview…','');
      state.text('Updating preview…');
      try{
        v.salary_breakup=salaryValue(d);
        salarySummary(d);
        extra.collect(v);
        const hint=offer.preview(v);
        const p=await api('preview_draft',{
          employee:v.employee||'',template:v.template,values:v.employee?v:{},template_only:v.employee?0:1
        });
        if(n!==previewSequence)return;
        pages=previewPages(p.html);
        const selectSalary=requested==='salary';
        showPage(!v.employee?'letter':selectSalary?'salary':part);
        pane.addClass('has-document');
        state.text(!v.employee?'Template preview · Select an employee to fill in the details.':p.missing.length?'Missing details · '+p.missing.map(k=>extra.label(k)).join(', '):hint||'Ready for review');
        if(requested==='salary'&&narrow.matches&&pages.salary&&!pane[0].matches(':modal'))pane[0].scrollIntoView({block:'center'});
      }catch(e){
        if(n===previewSequence)emptyPreview('Preview unavailable','Check the letter details, custom fields and salary rows, then retry.',true);
      }
    }
    screen.on('input change','input,select,textarea',event=>{
      if($(event.target).hasClass('al-employee-search'))return;
      if(event.target.hasAttribute('data-extra'))d.dirty=true;
      queuePreview();
    });
    screen.on('click','.grid-remove-rows,.grid-add-row',queuePreview);
    screen.on('editor-close',()=>{clearTimeout(previewTimer);previewSequence++;});
    const offer=window.appointmentOffer(d,letter,choices.structures,api,setSalary,refreshPreview,headOptions.company);
    d.fields_dict.joining_date.df.onchange=offer.invalidate;
    let templateSequence=0, salaryInitialized=!!letter;
    async function showTemplateFields(){
      ready=false;save.prop('disabled',true);const selected=d.get_value('template'),n=++templateSequence;if(!selected)return;
      const t=await api('get_template',{name:selected});if(n!==templateSequence)return;
      if(!salaryInitialized){setSalary(d,t.salary_breakup||(t.offer_structure||t.letter_kind==='Letter of Intent'?null:salaryDefaults()));salaryInitialized=true;}
      const wording=(t.body||'')+'\n'+(t.policies||'');
      const used=new Set([...wording.matchAll(/{{\s*(\w+)\s*}}/g)].map(m=>m[1]));used.add('issue_date');
      extra.template(t);
      if(offer.template(t))used.add('joining_date');
      overview.tokens.forEach(k=>{if(d.fields_dict[k])d.set_df_property(k,'hidden',!used.has(k));});
      ready=true;save.prop('disabled',saving);refreshPreview();
    }
    d.fields_dict.template.df.onchange=showTemplateFields;await showTemplateFields();

    let pending=0;
    d.fields_dict.employee.df.onchange=async()=>{offer.invalidate();const id=d.get_value('employee'),n=++pending;extra.employee({});if(!id){refreshPreview();return;}const v=await api('employee_defaults',{employee:id});if(n===pending&&id===d.get_value('employee')){extra.employee(v);for(const [k,val] of Object.entries(v)){if(n!==pending||id!==d.get_value('employee'))return;if(d.fields_dict[k]){if(Object.prototype.hasOwnProperty.call(masterOptions,k))d.set_df_property(k,'options',masterChoices(k,val));await d.set_value(k,val);}}refreshPreview();}};
    const searchInput=d.$wrapper.find('.al-employee-search'), results=d.$wrapper.find('.al-employee-results');
    const searchHelp=screen.find('.al-employee-help');
    function showEmployee(row){
      searchInput.val(row.employee_name).attr('title',employeeLabel(row));
      searchHelp.text(row.email||'No email configured');
    }
    let searchSequence=0, searchTimer;
    const employeeSeparator = ' — ';
    const employeeLabel = row => row.employee_name + employeeSeparator + (row.email || 'No email configured');
    async function searchEmployees(){
      const sequence=++searchSequence, text=searchInput.val();
      results.empty();
      try{
        const rows=await api('search_employees',{text});
        if(sequence!==searchSequence)return;
        if(!rows.length){results.text('No matching employees. Try another name or email.');return;}
        rows.forEach(row=>{
          const option=$('<button type="button" class="btn btn-default btn-block text-left" role="option"></button>').text(employeeLabel(row));
          option.on('click',async()=>{++searchSequence;clearTimeout(searchTimer);showEmployee(row);results.empty();await d.set_value('employee',row.value);});
          results.append(option);
        });
      }catch(error){if(sequence===searchSequence)results.text('Employee search unavailable. Try again.');}
    }
    searchInput.on('input',()=>{
      searchInput.removeAttr('title');
      searchHelp.text('Choose an employee from the search results.');
      ++searchSequence;clearTimeout(searchTimer);if(d.get_value('employee')){emptyPreview('Updating preview','Choose a search result.');d.set_value('employee','');}results.empty();searchTimer=setTimeout(searchEmployees,250);});
    searchInput.on('focus',()=>{if(!d.get_value('employee'))searchEmployees();});
    searchInput.on('keydown',event=>{if(event.key==='ArrowDown'){event.preventDefault();results.find('button').first().trigger('focus');}if(event.key==='Escape'){++searchSequence;results.empty();}});
    results.on('keydown','button',function(event){if(event.key==='ArrowDown'){event.preventDefault();$(this).next('button').trigger('focus');}if(event.key==='ArrowUp'){event.preventDefault();$(this).prev('button').trigger('focus');}});
    d.$wrapper.on('editor-close',()=>{++searchSequence;clearTimeout(searchTimer);});
    if(letter?.employee){const rows=await api('search_employees',{employee:letter.employee});if(rows.length)showEmployee(rows[0]);else{await d.set_value('employee','');results.text('This employee is no longer accessible. Select another employee.');}}

  }
  async function open(name) {
    clearDeadline();current=null;
    if(pdfDoc){pdfDoc.destroy();pdfDoc=null;}pdfPage=1;pdfZoom=1;
    const token=++sequence; const [c,markup]=await Promise.all([api('get',{name}),api('preview',{name})]);if(token!==sequence)return;current=c;
    let actions='';
    if(overview.is_hr) {
      if(c.status==='Draft')actions=btn('Edit details','edit')+btn('Submit for approval','submit',true);
      if(c.status==='Pending Approval')actions=btn('Return to draft','return')+(c.template_snapshot.signatory===frappe.session.user?btn('Approve & sign','approve',true):'');
      if(!['Completed','Cancelled','Declined'].includes(c.status))actions+=btn('Cancel letter','cancel');
    }
    if(c.status==='Awaiting Employee'&&c.recipient===frappe.session.user&&!c.expired)actions+=btn('Decline','decline')+btn('Review & acknowledge','acknowledge',true);
    root.html(`<div class="al-intro"><div><button class="al-back" data-action="home">← All letters</button><h1>${esc(c.values.employee_name)}</h1><p>Appointment letter · ${esc(c.employee)} · ${esc(c.name)}</p></div>${badge(c.expired?'Expired':c.status)}</div>
      <div class="al-steps">${['Draft','Pending Approval','Awaiting Employee','Completed'].map((s,i)=>`<span class="${s===c.status?'active':''}"><b>${i+1}</b>${esc(s)}</span>`).join('')}</div>
      <div class="al-layout"><section class="al-preview"><div class="al-toolbar"><div><h2>Document preview</h2><small>${c.status==='Draft'?'Save your changes to update this preview.':'Terms are frozen for this version.'}</small></div><div class="al-actions">${btn('Letter','html')}${btn('PDF','pdf')}${btn('Download PDF','download')}${btn('Without letterhead','plain-pdf')}${c.status==='Completed'?btn('Download acknowledgement','evidence'):''}</div></div><iframe title="Appointment letter preview" sandbox="" class="al-frame"></iframe></section>
      <aside><section class="al-panel al-summary"><span class="al-eyebrow">NEXT STEP</span><h2>${esc(c.expired?'Invitation expired':({'Draft':'Review the details','Pending Approval':'Authorized signatory review','Awaiting Employee':'Employee acknowledgement','Completed':'Signed and complete','Cancelled':'Letter cancelled','Declined':'Employee declined'}[c.status]))}</h2>
      ${(c.wording_warnings||[]).map(w=>`<div class="al-warning">${esc(w)}</div>`).join('')}${c.missing.length?`<div class="al-warning">Complete: ${c.missing.map(esc).join(', ')}</div>`:''}${c.template_approval_state==='unapproved'?`<div class="al-warning">This template is not approved. ${btn('Review template','review-template')}</div>`:c.template_approval_state==='changed'?'<div class="al-warning">Template details changed. Edit and save this draft, then review the updated preview.</div>':''}
      <dl><dt>Template</dt><dd>${esc(c.template_snapshot.title)}</dd><dt>Authorized signatory</dt><dd>${esc(c.template_snapshot.signatory)}<small>${esc(c.template_snapshot.signatory_title)}</small></dd><dt>Employee login</dt><dd>${esc(c.recipient||c.recipient_preview||'No linked employee login')}</dd>${c.expires?`<dt>Respond by</dt><dd>${esc(c.expires)} ${esc(c.deadline_timezone||'')}</dd>`:''}</dl>${c.email_status?`<p class="al-muted">Email delivery: ${esc(c.email_status)}</p>`:''}<div class="al-flow-actions">${actions}</div><dl><dt>Company acknowledgement</dt><dd>${c.company_signature?esc(c.company_signature.name)+' / '+esc(c.company_signature.at):'Awaiting authorized signatory'}</dd><dt>Employee acknowledgement</dt><dd>${c.employee_signature?esc(c.employee_signature.name)+' / '+esc(c.employee_signature.at):'Not acknowledged'}</dd></dl><p class="al-muted">Signing uses a logged-in account, consent and a typed acknowledgement.</p></section>
      <section class="al-panel al-summary"><h2>Activity</h2><ol class="al-history">${[...c.history].reverse().map(h=>`<li><b>${esc(h.action)}</b>${h.reason?'<div>'+esc(h.reason)+'</div>':''}<small>${esc(h.actor)}<br>${esc(h.at)}</small></li>`).join('')}</ol>${['return_reason','decline_reason','cancel_reason'].filter(k=>c[k]).map(k=>`<p><b>${esc(frappe.model.unscrub(k))}</b><br>${esc(c[k])}</p>`).join('')}</section></aside></div>`);
    const previewDoc=new DOMParser().parseFromString(markup,'text/html');
    root.find('iframe')[0].srcdoc=fitLetterhead(previewDoc)?'<!doctype html>'+previewDoc.documentElement.outerHTML:markup;
    root.find('.al-preview').append(`<div class="al-pdf" hidden><div class="al-toolbar">${btn('Previous page','pdf-prev')}<span class="al-page-count" aria-live="polite"></span>${btn('Next page','pdf-next')}<label>Zoom <select class="al-pdf-zoom" aria-label="PDF zoom"><option value="0.75">75%</option><option value="1" selected>Fit width</option><option value="1.25">125%</option><option value="1.5">150%</option></select></label></div><div class="al-pdf-canvas"><canvas role="img" aria-label="Rendered appointment letter PDF page"></canvas></div></div>`);
    root.data('markup',markup);watchDeadline();
  }
  async function action(kind) {
    if(kind==='evidence'){window.open('/api/method/sr_hrms.services.appointments.acknowledgement_evidence?name='+encodeURIComponent(current.name),'_blank','noopener');return;}
    if(kind==='home')return home();if(kind==='new')return editor();if(kind==='templates')return templates();if(kind==='review-template')return editTemplate(current.template);if(kind==='edit')return editor(current);
    if(kind==='html'){root.find('.al-pdf').prop('hidden',true);root.find('.al-frame').show();return;}
    if(kind==='pdf-prev'||kind==='pdf-next'){pdfPage+=kind==='pdf-next'?1:-1;pdfPage=Math.max(1,Math.min(pdfPage,pdfDoc.numPages));return renderPDF();}
    if(kind==='plain-pdf'){window.open('/api/method/sr_hrms.services.appointments.pdf?name='+encodeURIComponent(current.name)+'&without_letterhead=1','_blank','noopener');return;}
    if(kind==='pdf'||kind==='download') {
      const url='/api/method/sr_hrms.services.appointments.pdf?name='+encodeURIComponent(current.name);
      if(kind==='download'){window.open(url,'_blank','noopener');return;}
      root.find('.al-frame').hide();root.find('.al-pdf').prop('hidden',false);root.find('.al-page-count').text('Loading PDF…');
      try {
        if(!pdfDoc){const pdfjs=await import('/assets/sr_hrms/vendor/pdfjs/pdf.min.mjs');pdfjs.GlobalWorkerOptions.workerSrc='/assets/sr_hrms/vendor/pdfjs/pdf.worker.min.mjs';pdfDoc=await pdfjs.getDocument({url,isEvalSupported:false}).promise;}
        await renderPDF();
      }catch(e){root.find('.al-page-count').text('PDF preview unavailable. Use Download PDF or Letter preview.');throw e;}
      return;
    }
    if(['approve','acknowledge'].includes(kind))return responseDialog=dialog((kind==='approve'?'Approve and issue ':'Acknowledge ')+(current.template_snapshot.letter_kind||'Appointment Letter'),[
      {fieldtype:'HTML',options:`<p>${kind==='approve'?`This signs and issues the letter to ${esc(current.recipient_preview||'the linked employee')}. ${(current.template_snapshot.letter_kind||'Appointment Letter')==='Appointment Letter'?'Department, designation, joining date, employment type and work location from this letter will be saved to the existing Employee profile. Blank optional fields will keep their current values. ':''}${current.template_snapshot.letter_kind==='Letter of Intent'?'Acceptance closes exactly 24 hours after issue. ':''}${current.template_snapshot.email_notifications?'An invitation email will be queued.':'Email notifications are disabled for this template.'}`:'Please read the full preview before accepting. Your acknowledgement applies to this exact version.'}</p>`},
      {fieldname:'signature',fieldtype:'Data',label:'Type your full name',reqd:1},
      {fieldname:'consent',fieldtype:'Check',label:kind==='approve'?`I approve these terms and authorize issuing this ${(current.template_snapshot.letter_kind||'Appointment Letter').toLowerCase()}.`:`I have read and accept this ${(current.template_snapshot.letter_kind||'Appointment Letter').toLowerCase()} using my typed electronic acknowledgement.`,reqd:1}],async v=>{if(kind==='acknowledge')return respond(kind,v);await api('act',{name:current.name,revision:current.revision,action:kind,...v});await open(current.name);},kind==='approve'?'Approve, sign & issue':'Accept & acknowledge');
    if(['return','cancel','decline'].includes(kind))return responseDialog=dialog(frappe.model.unscrub(kind)+' letter',[{fieldname:'reason',fieldtype:'Small Text',label:'Reason',reqd:1}],async v=>{if(kind==='decline')return respond(kind,v);await api('act',{name:current.name,revision:current.revision,action:kind,...v});await open(current.name);},'Confirm');
    if(kind==='submit'){await api('act',{name:current.name,revision:current.revision,action:kind});return open(current.name);}
  }
  async function renderPDF(){
    const p=await pdfDoc.getPage(pdfPage),container=root.find('.al-pdf-canvas')[0],canvas=container.querySelector('canvas');
    const width=Math.max(250,container.clientWidth-32)*pdfZoom,base=p.getViewport({scale:1}),ratio=window.devicePixelRatio||1;
    const viewport=p.getViewport({scale:width/base.width*ratio});canvas.width=viewport.width;canvas.height=viewport.height;canvas.style.width=width+'px';canvas.style.height=viewport.height/ratio+'px';
    await p.render({canvasContext:canvas.getContext('2d'),viewport}).promise;root.find('.al-page-count').text(`Page ${pdfPage} of ${pdfDoc.numPages}`);
  }
  root.on('change','.al-pdf-zoom',e=>run(async()=>{pdfZoom=Number(e.target.value);await renderPDF();}));
  root.on('click','[data-action]',e=>run(()=>action(e.currentTarget.dataset.action)));
  root.on('click','[data-letter]',e=>run(()=>open(e.currentTarget.dataset.letter)));
  wrapper.appointment_load=async()=>{await home();const id=new URLSearchParams(location.search).get('letter');if(id)await open(id);};
};
frappe.pages['appointment-letters'].on_page_show = wrapper => wrapper.appointment_load?.();
