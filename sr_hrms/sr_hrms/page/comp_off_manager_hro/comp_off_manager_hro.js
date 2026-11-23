frappe.pages['comp-off-manager-hro'].on_page_load = function(wrapper) {
  const page=frappe.ui.make_app_page({parent:wrapper,title:__('Comp-off & Holiday Work'),single_column:true});
  const body=$('<div class="co-manager"></div>').appendTo(page.main), esc=v=>frappe.utils.escape_html(String(v??''));
  const api='sr_hrms.api.comp_off_manager.';
  let date=frappe.datetime.get_today(), field, sequence=0;
  field=page.add_field({fieldname:'date',label:'Work date',fieldtype:'Date',default:date,change:()=>{if(field?.get_value()){date=field.get_value();load();}}});
  function action(kind,row){
    const dialog=new frappe.ui.Dialog({title:kind==='approve'?'Approve request':'Reject request',fields:[
      {fieldtype:'HTML',fieldname:'summary'},
      {fieldtype:'Small Text',fieldname:'reason',label:'Review note',reqd:1}
    ],primary_action_label:kind==='approve'?'Approve':'Reject',primary_action:async values=>{
      dialog.get_primary_btn().prop('disabled',true);
      try{await frappe.call({method:api+'take_action',args:{action:kind,reason:values.reason,request:row.name}});
        dialog.hide();frappe.show_alert({message:'Work benefit '+(kind==='reject'?'rejected':'approved'),indicator:'green'});await load();
      }finally{dialog.get_primary_btn().prop('disabled',false);}
    }});
    dialog.fields_dict.summary.$wrapper.html(`<p><strong>${esc(row.employee_name)}</strong> &middot; ${esc(date)}</p><p>${esc(row.benefit_type)} &middot; ${esc(row.comp_off_days)} day(s)</p><p>Approval checks recorded off-day work. Duplicate benefits are prevented.</p>`);dialog.show();
  }
  async function load(){const id=++sequence;body.html('<p role="status">Loading work benefits...</p>');
    try{const {message:data}=await frappe.call({method:api+'get_rows',args:{date}});if(id!==sequence)return;
      const validity=data.expiry_mode==='No Expiry'?'Comp-off credits do not expire.':`Comp-off validity: ${esc(data.expiry_mode==='Days'?data.validity_days:data.validity_months??3)} ${data.expiry_mode==='Days'?'days':'calendar months'} from work date. ${data.expiry_inclusive===false?'Use before the expiry date.':'Use through the expiry date.'}`;
      body.html(`<div class="ma-intro"><span class="ma-eyebrow">HOLIDAY & WEEKLY-OFF WORK</span><h3>Review comp-off requests and credits</h3><p>Record extra work through attendance. Depending on the assigned policy, eligible work is credited automatically or sent here for HR approval.</p><small>${data.rows.some(r=>r.assigned_policy)?'Expiry follows the assigned work-date policy; approved credits show their expiry below.':validity} Expiring credits are used first.</small></div>
      <div class="ma-summary"><div><span>Requests / credits</span><strong>${data.requests.length}</strong></div><div><span>Pending approval</span><strong>${data.requests.filter(r=>r.status==='Pending Approval').length}</strong></div><div><span>Approved</span><strong>${data.requests.filter(r=>r.status==='Approved').length}</strong></div></div>
      <label class="co-search">Find employee<input type="search" class="form-control" placeholder="Employee name"></label>
      <section data-panel="requests"><h4 class="co-requests-title">Requests and credits for this work date</h4><p>Review pending requests or inspect automatically approved credits. Approving a pending request credits the applicable benefit.</p><div class="ma-table-scroll"><table class="ma-table co-table"><thead><tr><th>Employee / reason</th><th>Days</th><th>Status</th><th>Benefit / expiry</th><th>Review</th></tr></thead><tbody>${data.requests.map((r,i)=>`<tr><td><a href="/app/holiday-work-request/${encodeURIComponent(r.name)}">${esc(r.employee_name)}</a><small>${esc(r.reason)}</small></td><td>${esc(r.comp_off_days)}</td><td>${esc(r.status)}<small>${esc(r.credit_source||'Employee request')}</small></td><td>${esc(r.benefit_type)}<small>${r.expiry_date?'Expires '+esc(r.expiry_date):(r.status==='Approved'&&r.benefit_type==='Comp-off leave'?'No expiry':'')}</small></td><td>${r.status==='Pending Approval'?`<button class="btn btn-primary co-approve" data-index="${i}">Approve</button> <button class="btn btn-default co-reject" data-index="${i}">Reject</button>`:`<a href="/app/holiday-work-request/${encodeURIComponent(r.name)}">View request</a>`}</td></tr>`).join('')||'<tr><td colspan="5">No requests or credits for this work date. Record eligible extra work in attendance, then process it under the assigned policy.</td></tr>'}</tbody></table></div></section>`);
      for(const kind of ['approve','reject'])body.find('.co-'+kind).on('click',function(){action(kind,data.requests[$(this).data('index')],data.requests[$(this).data('index')].benefit_type);});
      body.find('.co-search input').on('input',function(){const q=this.value.toLowerCase();body.find('tbody tr').each(function(){$(this).toggle($(this).find('td:first').text().toLowerCase().includes(q));});});
    }catch(e){if(id===sequence)body.html('<p role="alert">Could not load work benefits. Check access and use Reload.</p>');}
  }
  page.add_inner_button('All requests',()=>frappe.set_route('List','Holiday Work Request'));
  page.add_inner_button('Reload',load);load();
};

frappe.pages['comp-off-manager-hro'].on_page_show = function(){
  frappe.breadcrumbs.add({type:'Custom',route:'/app/leave-operations-hro',label:__('Leave & holidays')});
};
