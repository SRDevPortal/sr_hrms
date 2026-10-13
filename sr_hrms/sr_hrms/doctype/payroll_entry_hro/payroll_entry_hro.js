frappe.ui.form.on("Payroll Entry HRO", {
	payroll_type(frm) {
		frm.trigger("refresh");
	},
	refresh(frm) {
		frm.set_intro(__("Calculate regular monthly salaries here. Use Employee Exit HRO for exit clearance and final settlement based on the submitted final-month salary slip."), "blue");
		if (frm.doc.end_date && frm.doc.end_date >= frappe.datetime.get_today()) {
			frm.set_intro(__("This month has not ended. Only a configured demo site can preview salary slips; submission and payment remain blocked until month end."), "orange");
		}
		if (frm.doc.payroll_type && frm.doc.payroll_type !== "Regular") {
			frm.clear_custom_buttons();
			if (frm.doc.payroll_type === "Full and Final") {
				frm.set_intro(__("Use Employee Exit HRO to combine the final-month salary slip with reviewed additions, deductions and exit clearance."), "blue");
				frm.add_custom_button(__("Open Final Settlements"), () => frappe.set_route("List", "Employee Exit HRO"));
				return;
			}
			frm.set_intro(__("This payroll type is not supported. Calculation and salary-slip generation are disabled."), "orange");
			return;
		}
		const can_manage_payroll = (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))
			|| frappe.user.has_role("Accounts Manager HRO");
		if (frm.is_new() || !can_manage_payroll) {
			return;
		}
		const can_download_salary = ["HR HRO", "Admin HRO", "HR Manager HRO"].some(role => frappe.user.has_role(role))
			|| frappe.session.user === "Administrator";
		if (can_download_salary && ["Generated", "Reviewed", "Approved", "Submitted", "Paid/Locked"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Download Salary Excel"), () => {
				const method = "sr_hrms.services.salary_export.download_salary_excel";
				window.open(`/api/method/${method}?payroll_entry=${encodeURIComponent(frm.doc.name)}`, "_blank");
			});
		}
		if (["Draft", "Calculated"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Calculate Salary Days"), () => {
				return sr_hrms.run_request_action(frm, "calculate_salary_days");
			});
		}
		if (["Draft", "Calculated", "Generated"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Generate Salary Slips"), () => {
				return sr_hrms.run_request_action(frm, "generate_salary_slips");
			});
		}
		if (frm.doc.status === "Generated") {
			frappe.db.get_value("Company Payroll Settings HRO", frm.doc.company, "maker_checker_required")
				.then((response) => {
					if (response.message && response.message.maker_checker_required) {
						frm.add_custom_button(__("Mark Reviewed"), () => {
							frappe.prompt({fieldname: "remarks", fieldtype: "Small Text", label: __("Review Remarks")},
								(values) => sr_hrms.run_request_action(frm, "mark_reviewed", values),
								__("Review Payroll"));
						});
					} else {
						frm.add_custom_button(__("Submit Payroll"), () => {
							return sr_hrms.run_request_action(frm, "submit_payroll");
						});
					}
			});
		}
		if (frm.doc.status === "Reviewed") {
			frm.add_custom_button(__("Approve Payroll"), () => {
				return sr_hrms.run_request_action(frm, "approve_payroll");
			});
		}
		if (frm.doc.status === "Approved") {
			frm.add_custom_button(__("Submit Payroll"), () => {
				return sr_hrms.run_request_action(frm, "submit_payroll");
			});
		}
		if (frm.doc.status === "Submitted") {
			frm.add_custom_button(__("Mark Paid and Lock"), () => {
				return sr_hrms.run_request_action(frm, "mark_paid_and_lock");
			});
			frm.add_custom_button(__("Reverse Payroll"), () => {
				frappe.prompt({fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1},
					(values) => sr_hrms.run_request_action(frm, "reverse_payroll", values),
					__("Reverse Payroll"));
			});
		}
		if (["Generated", "Reviewed"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Withdraw for Recalculation"), () => {
				frappe.prompt({fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1},
					(values) => sr_hrms.run_request_action(frm, "withdraw_for_recalculation", values),
					__("Withdraw Payroll"));
			});
		}
		if (["Reversed", "Cancelled"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Create Replacement"), () => {
				frm.call("create_replacement").then((response) => {
					frappe.set_route("Form", "Payroll Entry HRO", response.message);
				});
			});
		}
	},
});
