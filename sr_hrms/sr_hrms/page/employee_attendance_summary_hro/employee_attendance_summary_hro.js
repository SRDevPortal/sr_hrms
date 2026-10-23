frappe.pages['employee-attendance-summary-hro'].on_page_load=function(wrapper){
 const page=frappe.ui.make_app_page({parent:wrapper,title:'Employee attendance & leave',single_column:true});
 const body=$('<div class="hr-register"><div class="hr-register-heading"><span>TEAM RECORDS</span><h2>Attendance & leave</h2><p>Review attendance, leave requests and holiday work in one place.</p></div><div class="hr-register-filters"></div><div class="hr-register-tabs" role="tablist" aria-label="Employee records"></div><div class="hr-register-results"></div></div>').appendTo(page.main);
 const esc=v=>frappe.utils.escape_html(String(v??''));
 const from=page.add_field({fieldname:'from',label:'From date',fieldtype:'Date',default:frappe.datetime.get_today().slice(0,8)+'01'});
 const to=page.add_field({fieldname:'to',label:'To date',fieldtype:'Date',default:frappe.datetime.get_today()});
 const person=page.add_field({fieldname:'person',label:'Employee name',fieldtype:'Select',options:[{value:'',label:'All employees'}]});
 [from,to,person].forEach(control=>{const field=$('<div class="hr-register-field"></div>').appendTo(body.find('.hr-register-filters'));$('<div class="hr-filter-label"></div>').text(control.df.label).appendTo(field);$(control.$wrapper).appendTo(field);});
 $('<button class="btn btn-primary">Show records</button>').appendTo(body.find('.hr-register-filters')).on('click',load);
 const tabs=['Employee totals','Attendance by date','Leave requests','Holiday work & comp-off'];let activeTab=0;
 function selectTab(index){activeTab=index;body.find('.hr-register-tabs button').each(function(i){$(this).attr('aria-selected',String(i===index)).toggleClass('is-active',i===index);});body.find('.hr-register-results>.bp-panel').each(function(i){$(this).prop('hidden',i!==index);});}
 tabs.forEach((label,i)=>$('<button type="button" role="tab"></button>').text(label).on('click',()=>selectTab(i)).appendTo(body.find('.hr-register-tabs')));
 let seq=0, exportData=null;
 const exportButton=$('<button class="btn btn-default" disabled>Export visible tab (CSV)</button>').appendTo(body.find('.hr-register-filters'));
 const safeCell=value=>{let text=String(value??'');if(/^[\s]*[=+@-]/.test(text))text="'"+text;return '"'+text.replace(/"/g,'""')+'"';};
 exportButton.on('click',()=>{
   if(!exportData)return;
   const panel=body.find('.hr-register-results>.bp-panel').eq(activeTab);
   const rows=[[tabs[activeTab]],[exportData],...panel.find('tr').toArray().map(tr=>$(tr).find('th,td').toArray().map(td=>$(td).text()))];
   const url=URL.createObjectURL(new Blob(['\ufeff'+rows.map(row=>row.map(safeCell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
   const a=document.createElement('a');a.href=url;a.download='hr-register-'+activeTab+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 });
 const record=(doctype,name,label)=>({label,href:'/app/'+frappe.router.slug(doctype)+'/'+encodeURIComponent(name)});

 function table(headers,rows){return `<div class="hr-report-scroll"><table class="table"><thead><tr>${headers.map(x=>`<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map(v=>`<td>${v&&typeof v==='object'?`<a href="${esc(v.href)}">${esc(v.label)}</a>`:esc(v)}</td>`).join('')}</tr>`).join('')||`<tr><td colspan="${headers.length}">No records for this selection.</td></tr>`}</tbody></table></div>`;}
 async function load(){const id=++seq;exportData=null;exportButton.prop('disabled',true);const selectedFrom=from.get_value(),selectedTo=to.get_value();const target=body.find('.hr-register-results');target.text('Loading...');try{const {message:d}=await frappe.call({method:'sr_hrms.api.hr_overview.register',args:{from_date:selectedFrom,to_date:selectedTo,employee:person.get_value()}});if(id!==seq)return;
 if(!person._loaded){person.df.options=[{value:'',label:'All employees'},...d.employees.map(e=>({value:e.name,label:e.full_name+' ('+e.employee_code+')'}))];person.refresh();person._loaded=true;}
 target.html(`<section class="bp-panel"><h3>Employee totals</h3><p class="bp-panel-note">Attendance and approved leave totals: selected dates. Leave ledger balance and comp-off balance: selected end date. Leave uses ledger posting dates, including backdated entries recorded later. Missing attendance is not counted as absent.</p>${table(['Employee','Recorded days','Present','Half day','Absent','Paid leave','Unpaid leave','Hours','Leave ledger balance at end date','Comp-off available'],d.summary.map(r=>[record('Employee',r.employee,r.employee_name),r.recorded_days,r.present,r.half_day,r.absent,r.paid,r.unpaid,r.hours,r.balances.map(b=>b.label+': '+b.days).join(', ')||'No ledger records',r.comp_off]))}</section><section class="bp-panel"><h3>Attendance by date</h3>${table(['Date','Employee','Status','Hours'],d.attendance.map(r=>[record('Attendance',r.name,r.attendance_date),r.employee_name,r.attendance_status,r.working_hours]))}</section><section class="bp-panel"><h3>Leave requests</h3><p class="bp-panel-note">Requests overlapping the selected range; days below are for the full request.</p>${table(['Employee','From','To','Days','Type','Status'],d.leaves.map(r=>[record('Leave Application',r.name,r.employee_name),r.from_date,r.to_date,r.total_leave_days,r.use_comp_off?'Comp-off':r.unpaid_leave_days?'Unpaid leave':'Paid leave',r.status]))}</section><section class="bp-panel"><h3>Holiday work / comp-off earned</h3>${table(['Employee','Work date','Benefit','Days','Extra pay (INR)','Status'],d.benefits.map(r=>[record('Holiday Work Request',r.name,r.employee_name),r.work_date,r.benefit_type,r.comp_off_days,r.extra_pay_amount,r.status]))}</section>`);
 exportData=`Selected dates: ${selectedFrom} to ${selectedTo}. Leave ledger and comp-off balances: ${selectedTo}; ledger posting-date basis. Leave request days cover the full request.`;exportButton.prop('disabled',false);
 selectTab(activeTab);
 }catch(e){target.text('Could not load. Check the dates and click Show records to retry.');}}
 page.page_form.hide();wrapper.load_report=load;
};frappe.pages['employee-attendance-summary-hro'].on_page_show=w=>w.load_report();
