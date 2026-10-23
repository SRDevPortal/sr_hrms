frappe.pages['monthly-leave-closing'].on_page_load=function(wrapper){
 const page=frappe.ui.make_app_page({parent:wrapper,title:'Monthly Leave Closing',single_column:true}), body=$('<div class="co-manager"></div>').appendTo(page.main),esc=v=>frappe.utils.escape_html(String(v??''));
 const month=page.add_field({fieldname:'month',label:'Month',fieldtype:'Date',default:frappe.datetime.add_months(frappe.datetime.month_start(),-1)});
 let busy=false;
 async function preview(post=0){if(busy)return;busy=true;try{
  const {message:r}=await frappe.call({method:'sr_hrms.api.leave_settlement.review_month',args:{month:month.get_value(),post},freeze:true});
  body.html(`<div class="ma-intro"><h3>${r.posted?'Month closed':'Review monthly leave'}</h3><p>Opening + credits - debits - encashment - transfers - expiry = closing ledger balance. Future leave reservations remain protected.</p></div>${r.errors.map(e=>`<p class="ma-error">${esc(e.employee)}: ${esc(e.message)}</p>`).join('')}<div class="ma-table-scroll"><table class="ma-table"><thead><tr>${['Employee','Leave type','Opening','Credits','Debits','Encashed days','Amount','Carry forward','Expired','Closing'].map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>${r.rows.map(row=>`<tr>${['employee_name','leave_type','opening','earned','used','encashed_days','amount','carry_forward_days','expired_days','closing'].map(k=>`<td>${esc(row[k])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`);
  if(!r.rows.length&&!r.errors.length)body.append('<p>No active leave allocations for this month.</p>');
  if(!post&&r.rows.length&&!r.errors.length)$('<button class="btn btn-primary" style="margin-top:16px">Confirm & close month</button>').appendTo(body).on('click',()=>frappe.confirm("Post this month's settlements? Leave balances will be updated.",()=>preview(1)));
 }finally{busy=false;}}
 page.set_primary_action('Preview month',()=>preview());page.add_inner_button('Settlement history',()=>frappe.set_route('List','Leave Monthly Settlement'));
 body.html('<div class="ma-intro"><h3>Close leave balances with a review</h3><p>Select a completed month and click Preview month. Nothing is saved until you confirm. Close months in order.</p><p>This page settles month-end balances under your HR policy: unused leave may carry forward, expire or be encashed. It does not approve leave requests. Automatic closing requires the scheduler and background worker.</p></div>');
};
