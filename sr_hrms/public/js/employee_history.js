(() => {
  window.renderEmployeeHistory = function(listview, punches) {
    if(frappe.boot?.hro_user_type !== 'Employee HRO') return;
    const root=$(listview.page.main);
    listview.page.clear_primary_action();
    listview.page.clear_secondary_action();
    $(listview.page.wrapper).addClass('employee-simple-history');
    root.children().not('.employee-history').hide();
    if(root.children('.employee-history').length)return;
    const esc=frappe.utils.escape_html;
    const panel=$(`<section class="employee-history"><h2>${punches?'My punch history':'My attendance'}</h2><p>${punches?'Your biometric device punches, shown by date and time.':'See your attendance status for each recorded day.'}</p><div class="employee-history-toolbar"><label>Month <input type="month" class="form-control"></label><button class="btn btn-default">Refresh</button></div><div class="employee-history-table"></div></section>`).appendTo(root);
    panel.find('input').val(frappe.datetime.get_today().slice(0,7));
    let revision=0;
    async function load(){
      const month=panel.find('input').val();if(!month)return;
      const version=++revision;
      panel.find('.employee-history-table').text('Loading...');
      try{
        const {message:rows}=await frappe.call({method:'sr_hrms.api.absence.attendance_history',args:{month:month+'-01',punches:punches?1:0}});
        if(version!==revision)return;
        const headers=punches?['Date','Time','Punch']:['Date','Status','Worked hours'];
        const body=rows.map(r=>punches?[frappe.datetime.str_to_user(r.time.split(' ')[0]),r.time.split(' ')[1],r.log_type==='IN'?'Punch in':'Punch out']:[frappe.datetime.str_to_user(r.attendance_date),r.attendance_status,Number(r.working_hours||0).toFixed(2)]);
        panel.find('.employee-history-table').html(`<table class="table"><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${body.map(c=>`<tr>${c.map((v,i)=>`<td>${i===(punches?2:1)?`<span class="history-status ${({'Present':'is-present','Absent':'is-absent','Half Day':'is-half','Punch in':'is-present','Punch out':'is-out'})[v]||'is-neutral'}">${esc(String(v))}</span>`:esc(String(v))}</td>`).join('')}</tr>`).join('')||'<tr><td colspan="3">No records for this month.</td></tr>'}</tbody></table>`);
      }catch(e){if(version===revision)panel.find('.employee-history-table').text('Could not load records. Click Refresh to retry.');}
    }
    panel.find('input').on('change',load);panel.find('button').on('click',load);load();
  };
})();
