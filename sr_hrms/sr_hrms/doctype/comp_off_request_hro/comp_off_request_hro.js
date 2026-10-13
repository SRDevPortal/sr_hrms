frappe.ui.form.on("Comp Off Request HRO", {
	onload(frm) {
		if (!frm.is_new() || frm.doc.employee) {
			return;
		}
		frappe.call({
			method: "sr_hrms.services.attendance.rules.get_employee_request_defaults",
		}).then(({ message }) => {
			if (message?.employee && !frm.doc.employee) {
				frm.set_value(message);
			}
		});
	},

	refresh(frm) {
        if (frappe.boot?.hro_user_type === "Employee HRO") { frappe.set_route("absence-hro"); return; }
		const employee_self_service = frappe.user.has_role("Employee HRO")
			&& !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))
			&& !frappe.user.has_role("HR User HRO");
		frm.set_df_property("employee", "read_only", employee_self_service ? 1 : 0);
		sr_hrms.update_request_guidance(frm);

		if (frm.is_new() || frm.is_dirty()) {
			return;
		}
		const is_requester = frm.doc.requested_by === frappe.session.user;
		const is_manager = (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"));
		if (frm.doc.status === "Draft" && (is_requester || is_manager)) {
			frm.add_custom_button(__("Submit for Approval"), () => {
				return sr_hrms.run_request_action(frm, "submit_for_approval");
			});
		}
		if (frm.doc.status === "Pending Approval" && is_manager) {
			frm.add_custom_button(__("Approve"), () => {
				return sr_hrms.run_request_action(frm, "approve");
			});
			frm.add_custom_button(__("Reject"), () => {
				frappe.prompt(
					[{ fieldname: "review_notes", fieldtype: "Small Text", label: __("Review Notes"), reqd: 1 }],
					(values) => sr_hrms.run_request_action(frm, "reject", values),
					__("Reject Comp Off")
				);
			});
		}
		const can_cancel = (["Draft", "Pending Approval"].includes(frm.doc.status) && (is_requester || is_manager))
			|| (frm.doc.status === "Approved" && is_manager);
		if (can_cancel) {
			frm.add_custom_button(__("Cancel Request"), () => {
				frappe.prompt(
					[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: frm.doc.status === "Approved" }],
					(values) => sr_hrms.run_request_action(frm, "cancel_request", values),
					__("Cancel Comp Off")
				);
			});
		}
	},
});
