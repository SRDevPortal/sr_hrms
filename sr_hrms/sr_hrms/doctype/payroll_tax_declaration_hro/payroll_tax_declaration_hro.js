frappe.ui.form.on("Payroll Tax Declaration HRO", {
	refresh(frm) {
		if (frm.is_new()) return;
		if (frm.doc.status === "Draft" || frm.doc.status === "Rejected") {
			frm.add_custom_button(__("Submit for Approval"), () => sr_hrms.run_request_action(frm, "submit_for_approval"));
		}
		if (frm.doc.status === "Pending Approval") {
			frm.add_custom_button(__("Approve"), () => sr_hrms.run_request_action(frm, "approve"));
		}
		if (frm.doc.status === "Approved") {
			frm.add_custom_button(__("Retire"), () => sr_hrms.run_request_action(frm, "retire"));
		}
	}
});
