frappe.pages['attendance-correction-hro'].on_page_load=function(wrapper){
 const page=frappe.ui.make_app_page({parent:wrapper,title:'Attendance HRO correction',single_column:true});
 const body=$('<div class="absence-hro-workspace"><header class="absence-hro-heading"><h2>Correct my attendance</h2><p>Missed a punch or recorded the wrong time? Enter the correct times below. HR HRO will review your request.</p></header><section class="absence-hro-card"><div class="correction-fields"></div><button class="btn btn-primary">Send to HR HRO</button></section><section class="absence-hro-card"><h3>My requests</h3><div class="correction-history"></div></section></div>').appendTo(page.main);
 const fields=new frappe.ui.FieldGroup({body:body.find('.correction-fields'),fields:[
 {fieldname:'attendance_date',label:'Attendance HRO date',fieldtype:'Date',default:frappe.datetime.get_today(),reqd:1},
 {fieldname:'in_time',label:'Correct punch-in time',fieldtype:'Time',reqd:1},
 {fieldname:'out_time',label:'Correct punch-out time',fieldtype:'Time',reqd:1},
 {fieldname:'next_day',label:'Punch-out is the next day (night shift)',fieldtype:'Check'},
 {fieldname:'reason',label:'Why does this need correction?',fieldtype:'Small Text',reqd:1}]});fields.make();
 const esc=frappe.utils.escape_html;
 async function history(){const {message:rows}=await frappe.call('sr_hrms.api.absence.my_corrections');body.find('.correction-history').html(rows.length?'<div style="overflow:auto"><table class="table"><thead><tr><th>Date</th><th>Requested IN</th><th>Requested OUT</th><th>Status</th><th>HR HRO notes</th></tr></thead><tbody>'+rows.map(r=>`<tr><td>${esc(frappe.datetime.str_to_user(r.attendance_date))}</td><td>${esc(r.requested_in_time||'')}</td><td>${esc(r.requested_out_time||'')}</td><td>${esc(r.status)}</td><td>${esc(r.review_notes||'')}</td></tr>`).join('')+'</tbody></table></div>':'No correction requests yet.');}
 body.find('button').on('click',async()=>{const values=fields.get_values();if(!values)return;await frappe.call({method:'sr_hrms.api.absence.request_correction',args:values,freeze:true});frappe.show_alert({message:'Request sent to HR HRO',indicator:'green'});await history();});wrapper.reload_corrections=history;
};frappe.pages['attendance-correction-hro'].on_page_show=wrapper=>wrapper.reload_corrections();
