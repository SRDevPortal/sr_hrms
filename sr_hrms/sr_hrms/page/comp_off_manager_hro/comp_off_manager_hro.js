frappe.pages['comp-off-manager-hro'].on_page_load = function(wrapper) {
  const page=frappe.ui.make_app_page({parent:wrapper,title:__('Comp-off & Holiday Work'),single_column:true});
  const body=$('<div class="co-manager"></div>').appendTo(page.main), esc=v=>frappe.utils.escape_html(String(v??''));
  const api='sr_hrms.api.comp_off_manager.';
  let date=frappe.datetime.get_today(), field, sequence=0, activeTab='mark';
  field=page.add_field({fieldname:'date',label:'Work date',fieldtype:'Date',default:date,change:()=>{if(field?.get_value()){date=field.get_value();load();}}});
  function action(kind,row,benefit,selection={}){
    const mark=kind==='mark';
    const dialog=new frappe.ui.Dialog({title:mark?'Mark & approve '+benefit:kind==='approve'?'Approve request':'Reject request',fields:[
      {fieldtype:'HTML',fieldname:'summary'},
      ...(mark?[{fieldtype:'Select',fieldname:'days',label:'Benefit days',options:'1 Full Day\n0.5 Half Day',default:selection.days||'1 Full Day',reqd:1}]:[]),
      {fieldtype:'Small Text',fieldname:'reason',label:mark?'Reason for extra work':'Review note',default:selection.reason||'',reqd:1}
    ],primary_action_label:mark?'Mark & approve':kind==='approve'?'Approve':'Reject',primary_action:async values=>{
      dialog.get_primary_btn().prop('disabled',true);
      try{await frappe.call({method:api+'take_action',args:{action:kind,employee:row.employee,date,days:parseFloat(values.days),reason:values.reason,request:row.name}});
        dialog.hide();frappe.show_alert({message:'Work benefit '+(kind==='reject'?'rejected':'approved'),indicator:'green'});await load();
      }finally{dialog.get_primary_btn().prop('disabled',false);}
    }});
    dialog.fields_dict.summary.$wrapper.html(`<p><strong>${esc(row.employee_name)}</strong> &middot; ${esc(date)}</p><p>${esc(benefit)}${!mark?' &middot; '+esc(row.comp_off_days)+' day(s)':''}</p><p>${mark?'HR HRO confirms this extra work. Punch records are not required for direct marking.':'Approval checks recorded off-day work.'} Duplicate benefits are prevented.</p>`);dialog.show();
  }
  async function load(){const id=++sequence;body.html('<p role="status">Loading work benefits...</p>');
    try{const {message:data}=await frappe.call({method:api+'get_rows',args:{date}});if(id!==sequence)return;
      const validity=data.expiry_mode==='No Expiry'?'Comp-off credits do not expire.':`Comp-off validity: ${esc(data.expiry_mode==='Days'?data.validity_days:data.validity_months??3)} ${data.expiry_mode==='Days'?'days':'calendar months'} from work date. ${data.expiry_inclusive===false?'Use before the expiry date.':'Use through the expiry date.'}`;
      body.html(`<div class="ma-intro"><span class="ma-eyebrow">HOLIDAY & WEEKLY-OFF WORK</span><h3>Review extra work, award the right benefit</h3><p>Benefits follow the work-date policy, day type and employee employment type. Review the benefit shown for each employee.</p><small>${data.rows.some(r=>r.assigned_policy)?'Assigned employee policies may have different validity; review the row details.':validity} Expiring credits are used first.</small></div>
      <div class="ma-summary"><div><span>Employees</span><strong>${data.rows.length}</strong></div><div><span>Pending approval</span><strong>${data.requests.filter(r=>r.status==='Pending Approval').length}</strong></div><div><span>Approved</span><strong>${data.requests.filter(r=>r.status==='Approved').length}</strong></div></div>
      <div class="co-tabs" role="tablist" aria-label="Comp-off workflow"><button role="tab" data-tab="mark">Mark comp-off</button><button role="tab" data-tab="requests">Employee requests</button></div><label class="co-search">Find employee<input type="search" class="form-control" placeholder="Employee name or code"></label>
      <section data-panel="mark" role="tabpanel"><h4>Mark comp-off directly</h4><p>Choose an employee, Full Day or Half Day, and a reason. Review before crediting the benefit. Direct marking availability follows each employee's effective policy.</p>
      <div class="ma-table-scroll"><table class="ma-table co-table"><thead><tr><th>Employee</th><th>Day type</th><th>Worked hours</th><th>Comp-off to mark</th><th>Reason / action</th></tr></thead><tbody>${data.rows.map((r,i)=>`<tr><td><strong>${esc(r.employee_name)}</strong><small>${esc(r.employee_code)}</small></td><td>${esc(r.attendance_status)}<small>${esc(r.benefit==='Double pay'?r.total_pay_multiplier+'x total pay':r.benefit)}</small>${r.benefit==='Comp-off leave'?`<small>${r.comp_off_expiry?'Expires '+esc(r.comp_off_expiry):'No expiry'}</small>`:''}</td><td>${esc(r.working_hours)}</td><td><select class="form-control co-days" aria-label="Comp-off days for ${esc(r.employee_name)}" ${r.has_request?'disabled':''}><option>1 Full Day</option><option>0.5 Half Day</option></select></td><td>${r.has_request?'<span>Request already exists.</span> <button class="btn btn-default co-open-requests">View requests</button>':`<input class="form-control co-reason" aria-label="Reason for ${esc(r.employee_name)}" placeholder="Reason for extra work"><button class="btn btn-primary co-mark" data-index="${i}">Review & mark</button>`}</td></tr>`).join('')||'<tr><td colspan="5">No employees for this work date.</td></tr>'}</tbody></table></div>
      </section><section data-panel="requests" role="tabpanel"><h4 class="co-requests-title">Requests for this work date</h4><p>Review employee requests here. Approving a request credits the company benefit.</p><div class="ma-table-scroll"><table class="ma-table co-table"><thead><tr><th>Employee HRO / reason</th><th>Days</th><th>Status</th><th>Benefit / expiry</th><th>Review</th></tr></thead><tbody>${data.requests.map((r,i)=>`<tr><td><a href="/app/holiday-work-request/${encodeURIComponent(r.name)}">${esc(r.employee_name)}</a><small>${esc(r.reason)}</small></td><td>${esc(r.comp_off_days)}</td><td>${esc(r.status)}<small>${esc(r.credit_source||'Employee HRO request')}</small></td><td>${esc(r.benefit_type)}<small>${r.expiry_date?'Expires '+esc(r.expiry_date):(r.status==='Approved'&&r.benefit_type==='Comp-off leave'?'No expiry':'')}</small></td><td>${r.status==='Pending Approval'?`<button class="btn btn-primary co-approve" data-index="${i}">Approve</button> <button class="btn btn-default co-reject" data-index="${i}">Reject</button>`:`<a href="/app/holiday-work-request/${encodeURIComponent(r.name)}">View request</a>`}</td></tr>`).join('')||'<tr><td colspan="5">No requests for this date.</td></tr>'}</tbody></table></div></section>`);
      body.find('.co-mark').prop('disabled',function(){const item=data.rows[$(this).data('index')]; return item.allow_hr_direct===false || item.benefit==='No benefit';}).on('click',function(){const row=$(this).closest('tr');action('mark',data.rows[$(this).data('index')],data.rows[$(this).data('index')].benefit,{days:row.find('.co-days').val(),reason:row.find('.co-reason').val()});});
      function selectTab(tab){activeTab=tab;body.find('[data-panel]').prop('hidden',true).filter(`[data-panel="${tab}"]`).prop('hidden',false);body.find('[data-tab]').each(function(){$(this).attr('aria-selected',String($(this).data('tab')===tab));});}
      body.find('[data-tab]').on('click',function(){selectTab($(this).data('tab'));});
      body.find('.co-open-requests').on('click',()=>selectTab('requests'));
      selectTab(activeTab);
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
