frappe.ui.form.handlers["Additional Salary"] = {};
frappe.ui.form.on("Additional Salary", {
	refresh(frm) {
		if (frm.is_new()) return;
		const can_manage = (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO")) || frappe.user.has_role("Accounts Manager HRO");
		if (!can_manage) return;
		if (["Draft", "Rejected"].includes(frm.doc.status)) frm.add_custom_button(__("Submit for Approval"), () => sr_hrms.run_request_action(frm, "submit_for_approval"));
		if (frm.doc.status === "Pending Approval") {
			frm.add_custom_button(__("Approve"), () => sr_hrms.run_request_action(frm, "approve"));
			frm.add_custom_button(__("Reject"), () => frappe.prompt({fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1}, (values) => sr_hrms.run_request_action(frm, "reject", {reason: values.reason})));
		}
		if (frm.doc.status === "Approved") frm.add_custom_button(__("Retire"), () => sr_hrms.run_request_action(frm, "retire"));
	}
});

frappe.ui.form.on("Additional Salary", {onload(frm) { if(frm.is_new()) frm.doc.custom_sr_managed=1; }});
