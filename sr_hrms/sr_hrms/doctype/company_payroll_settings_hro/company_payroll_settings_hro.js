frappe.ui.form.on("Company Payroll Settings HRO", {
	refresh(frm) {
		if (frm.is_new()) return;
		const can_manage_payroll = frappe.session.user === "Administrator"
			|| (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))
			|| frappe.user.has_role("Accounts Manager HRO");
		if (can_manage_payroll) {
			frm.add_custom_button(__("Create India Payroll Template"), () => {
				frappe.call({
					method: "sr_hrms.setup.india_payroll.create_india_payroll_template",
					args: {company: frm.doc.company},
					freeze: true,
					freeze_message: __("Creating draft payroll rules..."),
				}).then((response) => frappe.msgprint(__("Created {0} draft rules and salary structure {1}.", [response.message.rules.length, response.message.salary_structure])));
			});
		}
	}
});
