frappe.ui.form.handlers["Attendance"] = {};
frappe.ui.form.on("Attendance", {
  setup(frm) {
    frm.set_query("shift_type", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
    frm.set_query("work_schedule", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
    for (const fieldname of ["first_checkin", "last_checkout"]) {
      frm.set_query(fieldname, () => ({ filters: { employee: frm.doc.employee } }));
    }
  },
});

frappe.ui.form.on("Attendance", {onload(frm) { if(frm.is_new()) frm.doc.custom_sr_managed=1; }});

frappe.ui.form.on('Attendance', {refresh(frm) {
  if(frm.is_new())return;
  frappe.call('sr_hrms.services.attendance_audit.access').then(({message:a})=>{
    if(a.allowed)frm.add_custom_button(__('Attendance history'),()=>{frappe.route_options={attendance_date:frm.doc.attendance_date};frappe.set_route('attendance-audit');});
  });
}});
