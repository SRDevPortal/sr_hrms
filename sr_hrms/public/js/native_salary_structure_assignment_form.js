frappe.ui.form.handlers["Salary Structure Assignment"] = {};
frappe.ui.form.on("Salary Structure Assignment", {
	async employee(frm) { await load_salary_payment_defaults(frm); },
	async from_date(frm) { await load_salary_payment_defaults(frm); },
	async manage_payroll_profile(frm) { if (frm.doc.manage_payroll_profile) await load_salary_payment_defaults(frm); },
	refresh(frm) {
        if (frm.is_new() && !frm._unified_setup) { frm._unified_setup = true; frm.set_value("manage_payroll_profile", 1); }
		frm.set_intro();
		const guidance = {
			Draft: "Check the salary details, save, then select Submit for Approval.",
			Rejected: "Update the salary details, save, then submit again for approval.",
			"Pending Approval": "Waiting for approval. A different authorised HR HRO or Admin HRO must approve this salary assignment.",
			Approved: "Salary approved for the dates below. Monthly payslips are created through Payroll Entry.",
			Active: "This salary applies for the dates below. Monthly payslips are created through Payroll Entry.",
		};
		if (!frm.is_new()) {
			frm.set_intro(__(guidance[frm.doc.status] || "Review the salary details and current status below."), "blue");
			frm.page.set_indicator(__(frm.doc.status || 'Draft'), ['Active','Approved'].includes(frm.doc.status) ? 'green' : 'orange');
		}
		if (frm.is_new() || frm.is_dirty()) return;
		if (frappe.session.user !== "Administrator" && !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO")) && !frappe.user.has_role("Accounts Manager HRO")) return;
		if (["Draft", "Rejected"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Submit for Approval"), () => sr_hrms.run_request_action(frm, "submit_for_approval"));
		}
		if (frm.doc.status === "Pending Approval") {
			frm.add_custom_button(__("Approve"), () => sr_hrms.run_request_action(frm, "approve"));
			frm.add_custom_button(__("Reject"), () => frappe.prompt(
				[{ fieldname: "reason", fieldtype: "Small Text", label: __("Rejection Reason"), reqd: 1 }],
				(values) => sr_hrms.run_request_action(frm, "reject", values),
				__("Reject Salary Revision")
			));
		}
		if (frm.doc.status === "Approved") {
			frm.add_custom_button(__("Retire"), () => sr_hrms.run_request_action(frm, "retire"));
		}
	}
});

async function load_salary_payment_defaults(frm) {
    if (!frm.doc.manage_payroll_profile || !frm.doc.employee || !frm.doc.from_date || !frm.is_new()) return;
    const key = frm.doc.employee + ':' + frm.doc.from_date;
    if (frm._payroll_defaults_key === key) return;
    frm._payroll_defaults_key = key;
    const {message} = await frappe.call({method:'sr_hrms.services.salary_setup.defaults', args:{employee:frm.doc.employee,from_date:frm.doc.from_date}});
    if (key !== frm.doc.employee + ':' + frm.doc.from_date) return;
    for (const [field,value] of Object.entries(message || {})) {
        if (frm.fields_dict['payroll_' + field]) await frm.set_value('payroll_' + field, value);
    }
    if (message?.pf_calculation_method === 'Fixed Amount' && (!frm.doc.pf_override_method || frm.doc.pf_override_method === 'Company Rule')) {
        await frm.set_value('pf_override_method', 'Fixed Employee Contribution');
        await frm.set_value('pf_override_amount', message.pf_fixed_amount);
    }
}

frappe.ui.form.on("Salary Structure Assignment", {onload(frm) { if(frm.is_new()) frm.doc.custom_sr_managed=1; }});
