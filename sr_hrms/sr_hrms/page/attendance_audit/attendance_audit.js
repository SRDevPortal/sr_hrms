frappe.pages['attendance-audit'].on_page_load = function(wrapper) {
 sr_hrms.hro_routes['attendance-audit']='attendance-audit';
 $(document).trigger('buopso-home-ready');
 const page=frappe.ui.make_app_page({parent:wrapper,title:__('Attendance History'),single_column:true});
 const body=$('<div class="ma-page"></div>').appendTo(page.main), esc=v=>frappe.utils.escape_html(String(v??''));
 const api='sr_hrms.services.attendance_audit.';
 let offset=0, sequence=0;
 const from=page.add_field({fieldname:'from_date',label:'Attendance from',fieldtype:'Date',default:frappe.datetime.get_today()});
 const to=page.add_field({fieldname:'to_date',label:'Attendance to',fieldtype:'Date',default:frappe.datetime.get_today()});
 const employee=page.add_field({fieldname:'employee',label:'Employee',fieldtype:'Link',options:'Employee',get_query:()=>({filters:{company:frappe.boot.hro_company}})});
 const batch=page.add_field({fieldname:'batch',label:'Batch ID',fieldtype:'Data'});
 const label=key=>({attendance_status:'Attendance result',processing_status:'Processing status',in_time:'IN',out_time:'OUT',manual_in_time:'Manual IN',manual_out_time:'Manual OUT',working_hours:'Worked hours',docstatus:'Document status'})[key]||key.replaceAll('_',' ');
 function changes(row){const before=JSON.parse(row.before_values||'{}'), after=JSON.parse(row.after_values||'{}');
  return Object.keys(after).filter(k=>JSON.stringify(before[k])!==JSON.stringify(after[k])).map(k=>`<div><strong>${esc(label(k))}</strong>: ${esc(before[k]??'Not recorded')} &rarr; ${esc(after[k]??'Empty')}</div>`).join('');}
 async function load(){const id=++sequence;body.html('<p role="status">Loading attendance history...</p>');
  try{const {message:data}=await frappe.call({method:api+'history',args:{from_date:from.get_value(),to_date:to.get_value(),employee:employee.get_value(),batch:batch.get_value(),start:offset}});
   if(id!==sequence)return;
   body.html(`<div class="ma-intro"><h3>Who changed attendance, and when</h3><p>Read-only history captured from the time attendance auditing was enabled. Earlier unlogged changes are not reconstructed. Times use the site timezone.</p></div><div class="ma-table-scroll"><table class="ma-table"><thead><tr><th>Employee / work date</th><th>Changed by / time</th><th>Action / source</th><th>Changes / reason</th></tr></thead><tbody>${data.rows.map(r=>`<tr><td><strong>${esc(r.employee_name)}</strong><small>${esc(r.employee)} &middot; ${esc(r.attendance_date)}</small></td><td>${esc(r.actor_name)}<small>${esc(r.actor)}<br>${esc(r.changed_at)}</small></td><td>${esc(r.action)}<small>${esc(r.source)}</small></td><td>${changes(r)}${r.reason?`<small>Reason: ${esc(r.reason)}</small>`:''}</td></tr>`).join('')||'<tr><td colspan="4">No recorded changes for these filters.</td></tr>'}</tbody></table></div><div style="display:flex;gap:12px;margin-top:16px"><button class="btn btn-default audit-prev" ${offset?'':'disabled'}>Previous</button><button class="btn btn-default audit-next" ${data.more?'':'disabled'}>Next</button></div>`);
   body.find('.audit-prev').on('click',()=>{offset=Math.max(0,offset-100);load();});body.find('.audit-next').on('click',()=>{offset+=100;load();});
  }catch(e){if(id===sequence)body.html('<p role="alert">Attendance history is available only to Admins and HR users authorised in Company settings.</p>');}}
 page.set_primary_action('View history',()=>{offset=0;load();});
 wrapper.load_attendance_audit=()=>{const date=frappe.route_options?.attendance_date;if(date){from.set_value(date);to.set_value(date);}offset=0;load();};
};
frappe.pages['attendance-audit'].on_page_show=wrapper=>wrapper.load_attendance_audit();
