frappe.pages['mark-attendance'].on_page_load = function(wrapper) {
  const page=frappe.ui.make_app_page({parent:wrapper,title:__('Mark Attendance'),single_column:true});
  const esc=v=>frappe.utils.escape_html(String(v??''));
  const timeLabel=value=>{if(!value)return 'Not recorded';const parts=String(value).split(' '),t=(parts[1]||parts[0]).split(':');const h=Number(t[0]);return Number.isFinite(h)?`${h%12||12}:${t[1]||'00'} ${h>=12?'PM':'AM'}${parts.length>1&&parts[0]!==date?' ('+parts[0]+')':''}`:String(value);};
  const timeValue=value=>String(value||'').replace('T',' ').split(' ').pop().slice(0,8);
  const attendanceTimes=(day,start,end,nextDay=false)=>({
    manual_in:start?`${day} ${start}`:'',
    manual_out:end?`${nextDay?frappe.datetime.add_days(day,1):day} ${end}`:''
  });
  const api='sr_hrms.api.manual_attendance.';
  const body=$('<div class="ma-page ma-inline"></div>').appendTo(page.main);
  frappe.call('sr_hrms.services.attendance_audit.access').then(({message:a})=>{if(a.allowed)page.add_inner_button(__('Attendance history'),()=>{frappe.route_options={attendance_date:date};frappe.set_route('attendance-audit');});});
  let rows=[],changes=new Map(),selected=new Set(),date=frappe.datetime.get_today(),loading=false,loadId=0,dateField,lastSaved='';
  page.add_inner_button(__('Date range'), async () => {
    if (changes.size || loading) return frappe.msgprint(__('Finish the single-day review first.'));
    await frappe.require('/assets/sr_hrms/js/range_attendance.js');
    window.openAttendanceRange(date, () => { if (!changes.size) load(); });
  });
  const dateBar=$('<div class="ma-date-bar"><label>Attendance date <input class="form-control ma-attendance-date" type="date"></label><button class="btn btn-default ma-previous">Previous day</button><button class="btn btn-default ma-today">Today</button><p>You can mark past attendance while the period is open. Closed periods and locked records cannot be changed.</p></div>').insertBefore(body);
  const dateInput=dateBar.find('input').val(date).attr('max',frappe.datetime.get_today());
  function chooseDate(next){
    if(!next||next>frappe.datetime.get_today()){dateInput.val(date);frappe.msgprint('Choose today or a past date.');return;}
    if(next===date)return;
    const apply=()=>{date=next;lastSaved='';dateInput.val(date);load();};
    if(changes.size)frappe.confirm('Discard unsaved attendance changes?',apply,()=>dateInput.val(date));else apply();
  }
  dateInput.on('change',()=>chooseDate(dateInput.val()));
  dateBar.find('.ma-previous').on('click',()=>chooseDate(frappe.datetime.add_days(date,-1)));
  dateBar.find('.ma-today').on('click',()=>chooseDate(frappe.datetime.get_today()));
  function updateCount(){
    body.find('.ma-count').text(`${changes.size} unsaved changes / ${selected.size} employees selected${rows.some(r=>r.suggested_status)?" / "+rows.filter(r=>r.suggested_status).length+" need review":""}`);
    for(const status of ['Present','Half Day','Absent','Not marked']) body.find(`[data-summary="${status}"]`).text(rows.filter(r=>((r.display_status==='Not Yet Checked In'?'Not marked':r.display_status)||r.status)===status).length);
        page.btn_primary.prop('disabled', !changes.size || loading);
    body.find('.ma-apply').prop('disabled',!selected.size);
    body.find('.ma-bulk-panel').toggle(selected.size>0);
    const timeSelected=rows.some(r=>selected.has(r.employee)&&r.time_based_marking);
    body.find('.ma-bulk-status option[value="Half Day"],.ma-bulk-panel button[data-status="Half Day"]').prop('disabled',timeSelected);
    if(timeSelected&&body.find('.ma-bulk-status').val()==='Half Day')body.find('.ma-bulk-status').val('Present').trigger('change');
  }
  function draw(){
    const departments=[...new Set(rows.map(r=>r.department))].sort();
    body.html(`<details class="ma-help"><summary>How to mark attendance</summary><p>Choose a status and enter actual IN/OUT times and a reason directly in the employee row. Use the row Review &amp; save button for one employee, or Review &amp; save changes for all pending rows. Select checkboxes for bulk marking.</p></details><div class="ma-summary" aria-label="Attendance overview for selected date">${['Present','Half Day','Absent','Not marked'].map(status=>`<div><span>${status}</span><strong data-summary="${status}">0</strong><small>${status==='Not marked'?'no saved record':'status for this date'}</small></div>`).join('')}</div><div class="ma-toolbar"><label>Find employee<input class="form-control ma-search" type="search" placeholder="Name or employee code"></label><label>Department<select class="form-control ma-dept"><option value="">All departments</option>${departments.map(d=>`<option>${esc(d)}</option>`).join('')}</select></label><label>Apply to selected<select class="form-control ma-bulk-status"><option value="Present">Present</option><option value="Absent">Absent</option><option value="Half Day">Half Day</option></select></label><label>Common IN<input class="form-control ma-bulk-in" type="time" step="60"></label><label>Common OUT<input class="form-control ma-bulk-out" type="time" step="60"></label><label>Break minutes<input class="form-control ma-bulk-break" type="number" min="0" max="1440" value="0"></label><label>Reason<input class="form-control ma-bulk-reason" placeholder="Reason for the change"></label><button class="btn btn-primary ma-apply">Apply &amp; review changes</button></div><p class="ma-count" role="status" aria-live="polite"></p><div class="ma-table-scroll"><table class="ma-table"><thead><tr><th><input type="checkbox" class="ma-select-all" aria-label="Select all visible editable employees"></th><th>Employee / shift</th><th>In / out time</th><th>Attendance</th><th>Mark as</th><th>IN time</th><th>OUT time</th><th>Break minutes</th><th>Reason / issue</th><th>Save</th></tr></thead><tbody>${rows.map((r,index)=>`<tr data-index="${index}"><td><input type="checkbox" class="ma-select" aria-label="Select ${esc(r.employee_name)}" ${r.blocked?'disabled':''}></td><td><strong>${esc(r.employee_name)}</strong><small>${esc(r.employee_code)} · ${esc(r.department)}</small><small>${esc(r.shift)}</small></td><td><small>IN: ${esc(timeLabel(r.effective_in||r.punch_in))}</small><small>OUT: ${esc(timeLabel(r.effective_out||r.punch_out))}</small><small>${esc(r.time_source||'Recorded punches')}</small>${r.time_source&&r.time_source!=='Recorded punches'?`<details><summary>Original punches</summary><small>IN: ${esc(timeLabel(r.punch_in))}</small><small>OUT: ${esc(timeLabel(r.punch_out))}</small></details>`:''}</td><td><strong>${esc(r.display_status||r.status)}</strong><small>${esc(r.day_type||'')}</small></td><td><select aria-label="Attendance for ${esc(r.employee_name)}" class="form-control ma-status" ${r.blocked?'disabled':''}><option value="">No change</option><option>Present</option><option>Absent</option><option>Half Day</option><option>Calculate from times</option></select></td><td><input aria-label="Manual in for ${esc(r.employee_name)}" class="form-control ma-in" type="time" step="60" value="${esc(timeValue(r.manual_in))}" ${r.blocked?'disabled':''}></td><td><input aria-label="Manual out for ${esc(r.employee_name)}" class="form-control ma-out" type="time" step="60" value="${esc(timeValue(r.manual_out))}" ${r.blocked?'disabled':''}></td><td><input aria-label="Break minutes for ${esc(r.employee_name)}" class="form-control ma-break" type="number" min="0" max="1440" value="${r.break_minutes||0}" ${r.blocked?'disabled':''}></td><td><input aria-label="Reason for ${esc(r.employee_name)}" class="form-control ma-reason" placeholder="Required for a change" ${r.blocked?'disabled':''}><small class="ma-error" role="alert">${esc(r.blocked||'')}</small></td><td><button type="button" class="btn btn-primary btn-sm ma-save-row" disabled>Review &amp; save</button></td></tr>`).join('')}</tbody></table></div><p class="ma-empty" hidden>No employees match your filters.</p>`);
    if(lastSaved)body.prepend($('<p class="alert alert-success ma-saved-message" role="status"></p>').text(lastSaved));
    if(rows.some(r=>r.time_based_marking))body.find('.ma-help p').text('For time-based policies, mark Present or Absent and enter actual times when device punches are unavailable. Review the calculated payable result and leave deduction before saving. Missing times require review. Other policies retain their configured marking options.');

    body.find('.ma-save-row').each(function(){const tr=$(this).closest('tr'),r=rows[tr.data('index')];$(this).prop('disabled',Boolean(r.blocked)).on('click',()=>{capture(tr);if(!changes.has(r.employee)){frappe.msgprint('Choose Mark as for this employee, enter actual times where required, and add a reason.');return;}review(r.employee);});});
    body.find('.ma-search,.ma-dept').on('input change',filter);
    const toolbar=body.find('.ma-toolbar');
    toolbar.children().slice(2).wrapAll('<div class="ma-bulk-panel"></div>');
    body.find('.ma-bulk-out').parent().after('<label><input type="checkbox" class="ma-bulk-next-day"> OUT is on the next day</label>');
    body.find('.ma-bulk-panel').prepend('<div class="ma-bulk-title"><strong>Common attendance &amp; timings</strong><small>Applies to selected employees, then opens one review of all unsaved changes. Save the whole batch together.</small></div>');
    body.find('tbody tr').each(function(){
      const tr=$(this),r=rows[tr.data('index')];
      if(r.time_based_marking){
        tr.children().eq(3).find('strong').first().text(r.calculated_result||r.display_status||r.status);
        $('<small></small>').text('HR presence: '+(r.hr_presence||'Not confirmed')).appendTo(tr.children().eq(3));
        tr.find('.ma-status option').each(function(){if(this.value&&!['Present','Absent'].includes(this.value))$(this).remove();});
        $('<small></small>').text('Presence only. Times determine payable attendance.').appendTo(tr.children().eq(4));
        if(r.allow_result_override&&!r.blocked)$('<button type="button" class="btn btn-default btn-sm">Override result</button>').appendTo(tr.children().last()).on('click',()=>{
          frappe.prompt([{fieldname:'status',label:'Override payable result',fieldtype:'Select',options:'Present\nHalf Day\nAbsent',reqd:1},
            {fieldname:'reason',label:'Override reason',fieldtype:'Small Text',reqd:1}],values=>{
              changes.set(r.employee,{employee:r.employee,modified:r.modified,status:values.status,reason:values.reason,override_result:1,
                ...attendanceTimes(date,tr.find('.ma-in').val(),tr.find('.ma-out').val(),tr.data('next-day')),break_minutes:tr.find('.ma-break').val()});
              review(r.employee);
            },'Explicit HR override');
        });
      }
      if(r.controlled)tr.find('.ma-status option').each(function(){if(this.value&&!r.policy_actions.includes(this.value))$(this).remove();});
      const statusCell=tr.children().eq(3);
      if(r.suggested_status)$('<small></small>').text('Needs review: '+r.suggested_status).appendTo(statusCell);
      if(r.short_leave_request)$('<a></a>').attr('href','/app/short-leave-request/'+encodeURIComponent(r.short_leave_request)).text('Short Leave: '+(r.short_leave_status||'Review')).appendTo(statusCell);
      const actions=(r.policy_actions||[]).filter(a=>['Short Leave','Approve suggestion','Return to automatic'].includes(a));
      if(!r.blocked)actions.forEach(action=>$('<button type="button" class="btn btn-default btn-sm"></button>').text(action).appendTo(tr.children().last()).on('click',()=>{if(changes.size){frappe.msgprint('Save or undo your pending attendance changes before using this action.');return;}policyAction(r,[action]);}));
    });
    // Direct row entry; bulk controls appear only on selection.
    prepareInlineRows();
    body.find('.ma-status').attr('title','Choose a status, calculate from manual times, or undo with No change');

    body.addClass('ma-show-times');
    $('<p class="ma-time-help">Enter status, actual IN/OUT times and reason directly in each row, or select employees for bulk marking. Changes are staged until Review & save changes. Use 24-hour times: 08:40 = morning, 20:40 = evening. Select next-day checkout only for overnight work.</p>').insertBefore(body.find('.ma-count'));
    body.find('.ma-select').on('change',function(){const r=rows[$(this).closest('tr').data('index')];this.checked?selected.add(r.employee):selected.delete(r.employee);updateCount();});
    body.find('.ma-select-all').on('change',function(){body.find('tbody tr:visible .ma-select:not(:disabled)').prop('checked',this.checked).trigger('change');});
    body.find('.ma-status,.ma-in,.ma-out,.ma-break,.ma-reason').on('input change',function(){capture($(this).closest('tr'));});
    body.find('.ma-apply').on('click',()=>{
      const reason=body.find('.ma-bulk-reason').val().trim();
      if(!selected.size||!reason){frappe.msgprint('Select employees and enter a reason first.');return;}
      const start=body.find('.ma-bulk-in').val(),end=body.find('.ma-bulk-out').val(),status=body.find('.ma-bulk-status').val();
      if(Boolean(start)!==Boolean(end)){frappe.msgprint('Enter both common IN and OUT times.');return;}
      if(status!=='Absent'&&start&&end&&!validTimeOrder(start,end,body.find('.ma-bulk-next-day').prop('checked')))return;
      if(status==='Absent'&&(start||end)){frappe.msgprint('Remove common work times when marking Absent.');return;}
      body.find('tbody tr').each(function(){const tr=$(this),r=rows[tr.data('index')];if(!selected.has(r.employee)||r.blocked)return;if(start&&end){tr.data('next-day',body.find('.ma-bulk-next-day').prop('checked'));tr.find('.ma-next-day').prop('checked',tr.data('next-day'));tr.find('.ma-in').val(start);tr.find('.ma-out').val(end);tr.find('.ma-break').val(body.find('.ma-bulk-break').val());}else if(status==='Absent'){tr.data('next-day',false);tr.find('.ma-next-day').prop('checked',false);tr.find('.ma-in,.ma-out').val('');tr.find('.ma-break').val(0);}tr.find('.ma-status').val(body.find('.ma-bulk-status').val()).trigger('change');tr.find('.ma-reason').val(reason);capture(tr);});
      review();
    });updateCount();
  }
  function prepareInlineRows(){
    const heads=body.find('.ma-table thead th');
    heads.eq(3).text('Attendance result');heads.last().text('Actions');
    heads.eq(3).before('<th class="ma-hours">Worked hours</th>');
    $('<label>Status<select class="form-control ma-filter-status"><option value="">All attendance</option><option>Needs review</option><option>Not marked</option><option>Present</option><option>Half Day</option><option>Absent</option></select></label>').insertBefore(body.find('.ma-bulk-panel')).on('change',filter);
    body.find('tbody tr').each(function(){
      const tr=$(this),r=rows[tr.data('index')],cells=tr.children();
      tr.data('next-day',Boolean(r.manual_out&&String(r.manual_out).split(' ')[0]>date));
      $('<label class="ma-next-day-label"><input type="checkbox" class="ma-next-day"> Next-day OUT</label>').appendTo(cells.eq(6));
      tr.find('.ma-next-day').prop('checked',tr.data('next-day')).prop('disabled',Boolean(r.blocked)).on('change',function(){tr.data('next-day',this.checked);capture(tr);});
      cells.eq(3).before($('<td class="ma-hours"></td>').text(r.working_hours ? Number(r.working_hours).toFixed(2)+' h' : 'Not recorded'));
      const actionCell=cells.last().addClass('ma-actions');
      if(r.blocked)$('<small class="ma-error"></small>').text(r.blocked).appendTo(actionCell);

      $('<small class="ma-pending"></small>').appendTo(cells.eq(3));
      $('<button type="button" class="btn btn-link btn-sm ma-undo" hidden>Undo change</button>').appendTo(actionCell).on('click',()=>{
        tr.data('next-day',Boolean(r.manual_out&&String(r.manual_out).split(' ')[0]>date));tr.find('.ma-status').val('');tr.find('.ma-in').val(timeValue(r.manual_in));tr.find('.ma-out').val(timeValue(r.manual_out));
        tr.find('.ma-next-day').prop('checked',tr.data('next-day'));tr.find('.ma-break').val(r.break_minutes||0);tr.find('.ma-reason').val('');capture(tr);
      });
    });

  }
  function validTimeOrder(start,end,nextDay){
    const seconds=value=>{const parts=value.split(':').map(Number);return parts[0]*3600+parts[1]*60+(parts[2]||0);};
    const duration=seconds(end)+(nextDay?86400:0)-seconds(start);
    if(duration<=0){frappe.msgprint('OUT must be after IN. Use 20:40 for 8:40 PM (08:40 is morning). For overnight work, select OUT is on the next day.');return false;}
    if(duration>86400){frappe.msgprint('The IN-to-OUT interval cannot exceed 24 hours. Check the next-day option and times.');return false;}
    return true;
  }
  function policyAction(row,actions){
    const dialog=new frappe.ui.Dialog({title:'Attendance policy action',fields:[
      {fieldname:'action',label:'Action',fieldtype:'Select',options:actions.join('\n'),reqd:1},
      {fieldname:'absence_type',label:'Absence type',fieldtype:'Select',options:'Early Departure\nLate Arrival\nOther shortage',default:'Other shortage',depends_on:'eval:doc.action==="Short Leave"'},
      {fieldname:'minutes',label:'Short leave minutes',fieldtype:'Float',depends_on:'eval:doc.action==="Short Leave"'},
      {fieldname:'reason',label:'Reason',fieldtype:'Small Text',reqd:1},
      {fieldname:'preview',fieldtype:'HTML'}],primary_action_label:'Review',primary_action:async()=>{
        const values=dialog.get_values();if(!values)return;
        const args={employee:row.employee,date,modified:row.modified,...values};
        const {message:preview}=await frappe.call({method:'sr_hrms.api.attendance_decisions.review',args});
        const text=preview.action==='Short Leave'?`${preview.minutes} minutes; ${preview.grace_exempt?'Covered by grace; ':''}${preview.deduction_days} day deduction (${preview.paid_days} paid leave / ${preview.unpaid_days} unpaid); ${preview.approval}`:`${preview.action}: ${preview.suggested||'Recalculate from recorded punches'}`;
        dialog.fields_dict.preview.$wrapper.text(text);
        frappe.confirm(esc(text),async()=>{
          dialog.get_primary_btn().prop('disabled',true);
          try{await frappe.call({method:'sr_hrms.api.attendance_decisions.review',args:{...args,save:1,quote:preview.quote}});dialog.hide();await load();}
          finally{dialog.get_primary_btn().prop('disabled',false);}
        });
      }});dialog.show();
  }
  function filter(){const q=body.find('.ma-search').val().toLowerCase(),dept=body.find('.ma-dept').val(),status=body.find('.ma-filter-status').val();body.find('tbody tr').each(function(){const r=rows[$(this).data('index')];$(this).toggle((!dept||r.department===dept)&&(!status||(status==='Needs review'?(r.suggested_status||r.calculated_result==='Needs Review'||r.display_status==='Needs Review'):status==='Not marked'?['Not marked','Not Yet Checked In'].includes(r.display_status||r.status):(r.calculated_result||r.display_status||r.status)===status))&&`${r.employee_name} ${r.employee_code}`.toLowerCase().includes(q));});body.find('.ma-empty').prop('hidden',body.find('tbody tr:visible').length>0);body.find('.ma-select-all').prop('checked',false);}
  function capture(tr){const r=rows[tr.data('index')],status=tr.find('.ma-status').val();if(status){changes.set(r.employee,{employee:r.employee,modified:r.modified,status,...attendanceTimes(date,tr.find('.ma-in').val(),tr.find('.ma-out').val(),tr.data('next-day')),break_minutes:tr.find('.ma-break').val(),reason:tr.find('.ma-reason').val()});}else changes.delete(r.employee);tr.toggleClass('ma-changed',Boolean(status));tr.find('.ma-error').text('');tr.find('.ma-pending').text(status?'Pending: '+status+' - review required':'');tr.find('.ma-undo').prop('hidden',!status);updateCount();}
  function errors(result){body.find('.ma-error').each(function(){const r=rows[$(this).closest('tr').data('index')];$(this).text(r.blocked||'');});for(const error of result.errors||[]){const index=rows.findIndex(r=>r.employee===error.employee);const tr=body.find(`tr[data-index="${index}"]`);tr.find('.ma-error').text($('<div>').html(error.message).text());tr.find('.ma-pending').text($('<div>').html(error.message).text());}if(result.errors?.length){frappe.show_alert({message:'Fix the highlighted rows before saving.',indicator:'orange'});return true;}return false;}
  async function review(onlyEmployee=null){if(loading)return;if(!changes.size){frappe.msgprint('Choose attendance for at least one employee.');return;}const payload=onlyEmployee?[changes.get(onlyEmployee)]:[...changes.values()];for(const change of payload){if(change.manual_in&&change.manual_out&&!validTimeOrder(timeValue(change.manual_in),timeValue(change.manual_out),change.manual_out.split(' ')[0]>date))return;}const reviewDate=date;loading=true;try{
    const {message:result}=await frappe.call({method:api+'review_changes',args:{date:reviewDate,changes:payload}});if(errors(result))return;
    const dialog=new frappe.ui.Dialog({title:`Review ${result.preview.length} attendance changes`,size:'extra-large',fields:[{fieldtype:'HTML',fieldname:'preview'}],primary_action_label:'Save Attendance',primary_action:async()=>{
      dialog.get_primary_btn().prop('disabled',true);
      try{const {message:saved}=await frappe.call({method:api+'review_changes',args:{date:reviewDate,changes:payload,save:1,quote:result.quote}});if(errors(saved)){dialog.hide();return;}dialog.hide();lastSaved=`Saved attendance for ${saved.saved} employee(s) on ${reviewDate}. The table and counts below show saved records.`;frappe.show_alert({message:lastSaved,indicator:'green'});const remaining=new Map(changes);payload.forEach(change=>remaining.delete(change.employee));await load(remaining);}finally{dialog.get_primary_btn().prop('disabled',false);}
    }});
    dialog.fields_dict.preview.$wrapper.html(`<p>${esc(reviewDate)} · Only these changes will be saved.</p><p class="ma-review-note">${result.preview.filter(r=>r.new.status==='Half Day').length} Half Day / ${result.preview.filter(r=>r.new.status==='Present').length} Present / ${result.preview.filter(r=>r.new.status==='Absent').length} Absent</p><div class="ma-table-scroll"><table class="ma-table"><thead><tr><th>Employee HRO</th><th>Previous</th><th>New status</th><th>Worked hours</th><th>Manual times</th><th>Reason</th></tr></thead><tbody>${result.preview.map(r=>`<tr><td>${esc(r.employee_name)}</td><td>${esc(r.old.status)}</td><td>${esc(r.new.result||r.new.status)}${r.new.short_leave?`<small>${esc(r.new.short_leave.deduction_days)} day deduction (${esc(r.new.short_leave.paid_days)} paid leave / ${esc(r.new.short_leave.unpaid_days)} unpaid); ${esc(r.new.short_leave.status)}</small>`:""}${r.override?"<small>Explicit HR override</small>":""}</td><td>${r.new.working_hours?esc(r.new.working_hours):(r.new.status==='Absent'?'0':'Not recorded')}</td><td>${esc(r.new.manual_in||'No manual times')}<br>${esc(r.new.manual_out)}</td><td>${esc(r.reason)}</td></tr>`).join('')}</tbody></table></div>`);dialog.show();
  }finally{loading=false;}}
  async function load(pending=new Map()){if(!(pending instanceof Map))pending=new Map();const id=++loadId;changes.clear();selected.clear();body.html('<p role="status">Loading employees…</p>');try{const {message:data}=await frappe.call({method:api+'get_rows',args:{date}});if(id!==loadId)return;rows=data.rows;draw();
      for(const [employee,change] of pending){
        const index=rows.findIndex(row=>row.employee===employee);if(index<0)continue;
        const tr=body.find(`tr[data-index="${index}"]`);
        tr.find('.ma-status').val(change.status);tr.find('.ma-in').val(timeValue(change.manual_in));tr.find('.ma-out').val(timeValue(change.manual_out));
        tr.find('.ma-break').val(change.break_minutes);tr.find('.ma-reason').val(change.reason);
        tr.data('next-day',Boolean(change.manual_out&&change.manual_out.split(' ')[0]>date));tr.find('.ma-next-day').prop('checked',tr.data('next-day'));
        changes.set(employee,change);tr.addClass('ma-changed');tr.find('.ma-pending').text('Pending: '+change.status+' - review required');tr.find('.ma-undo').prop('hidden',false);
      }
      updateCount();body.prepend($('<p class="ma-period-state" role="status"></p>').text(data.closed ? date+' — Period closed: view only' : date+' — Open for marking (individual locked records remain protected)'));}catch(e){if(id===loadId)body.html('<p role="alert">Could not load attendance. Check the date and your access, then use Reload.</p>');}}
  page.set_primary_action('Review & save changes',()=>review());
  page.add_inner_button('Reload',()=>{if(changes.size)frappe.confirm('Discard unsaved changes?',load);else load();});
  window.addEventListener('beforeunload',e=>{if(changes.size){e.preventDefault();e.returnValue='';}});
  load();
};
frappe.pages['mark-attendance'].on_page_show = function () {
  frappe.breadcrumbs.add({type:'Custom',route:'/app/attendance-operations-hro',label:__('Attendance')});
};
