frappe.ui.form.handlers["Additional Salary"] = {};
frappe.ui.form.on("Additional Salary", {
	refresh(frm) {
		if (frm.is_new()) return;
		const can_manage = (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO")) || frappe.user.has_role("Accounts Manager HRO");
		if (!can_manage) return;
		if (["Draft", "Rejected", "Pending Approval"].includes(frm.doc.status)) {
			frm.set_intro(__("Save your changes, then activate this adjustment to include it in payroll. No separate approval is required."));
			if (!frm.is_dirty()) frm.add_custom_button(__("Activate Adjustment"), () => sr_hrms.run_request_action(frm, "activate"));
		}
		if (frm.doc.status === "Approved") frm.add_custom_button(__("Retire"), () => sr_hrms.run_request_action(frm, "retire"));
	}
});

frappe.ui.form.on("Additional Salary", {onload(frm) { if(frm.is_new()) frm.doc.custom_sr_managed=1; }});
