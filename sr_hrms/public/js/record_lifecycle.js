// Default visibility only: removing this list filter never grants extra access.
(() => {
    const types = ['Joining Application','Employee Performance Case','Employee Appointment Letter',
        'Employee','Attendance','Employee Checkin','Attendance Request','Attendance Regularization',
        'Employee Profile Change Request','Leave Application','Leave Allocation','Leave Policy Assignment',
        'Additional Salary','Payroll Entry','Salary Slip','HR Policy Settings','HR Policy Assignment',
        'Holiday Work Request','Early Departure Request','Short Leave Request','Overtime Approval',
        'HR Asset Record','HR Clearance Case','HR Employee Request','Employee Separation',
        'Department','Designation','Branch','Employment Type','Employee Grade','Attendance Policy',
        'Work Schedule','Shift Type','Holiday List','Leave Type','Leave Policy','Leave Period','Salary Component',
        'Salary Structure','Salary Structure Assignment','Employee Payroll Profile','Company Payroll Settings',
        'Payroll Rule','Payroll Cycle','Attendance Device','Employee Biometric Mapping','Shift Assignment','Work Schedule Assignment'];
    frappe.listview_settings ||= {};
    function installFilters() { for(const dt of types) {
        const settings = frappe.listview_settings[dt] ||= {}, previous = settings.onload;
        if(previous?._sr_retention) continue;
        settings.onload = function(list) {
            previous?.call(this,list);
            if(frappe.boot.hro_company && frappe.get_meta(dt).fields.some(f=>f.fieldname==='custom_sr_archived') &&
                !list.filter_area.get().some(f=>f[1]==='custom_sr_archived')) {
                list.filter_area.add([[dt,'custom_sr_archived','=',0]]);
            }
        };
        settings.onload._sr_retention = true;
    }}
    frappe.provide('sr_hrms');
    sr_hrms.install_retention_filters = installFilters;
    installFilters();
    frappe.ui.form.on('Company', {setup(frm) {
        frm.set_query('user','custom_sr_draft_delete_users',()=>({query:'sr_hrms.services.record_lifecycle.hr_user_query'}));
    }});
    for(const dt of types) {
        frappe.ui.form.on(dt, {refresh(frm) {
            if(!frappe.boot.hro_company || frm.is_new() || !frm.meta.fields.some(f=>f.fieldname==='custom_sr_archived')) return;
            frm.add_custom_button(__('Record Management'),()=>frappe.set_route('record-management'));
            if(frm.doc.custom_sr_archived) frm.set_intro(__('Archived record. Restore it from Record Management before changing it.'),'yellow');
        }});
    }
})();
