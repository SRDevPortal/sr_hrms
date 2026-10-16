frappe.ui.form.handlers['Salary Structure'] = {};
frappe.ui.form.on('Salary Structure', {
    onload(frm) { if (frm.is_new()) frm.doc.custom_sr_managed = 1; },
    refresh(frm) { sr_hrms.setup_salary_detail_grid(frm); }
});
