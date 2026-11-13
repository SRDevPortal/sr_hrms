frappe.ui.form.handlers["Payroll Entry"] = {};
frappe.ui.form.on("Payroll Entry", {
	setup(frm) {
		frm.set_query("attendance_period", () => ({filters: {company: frm.doc.company, status: "Closed"}}));
		frm.set_query("payroll_period", () => ({filters: {company: frm.doc.company, status: "Open"}}));
	},
	async payroll_period(frm) {
		if (!frm.doc.payroll_period || !["Draft", "Calculated"].includes(frm.doc.status || "Draft")) return;
		const selected = frm.doc.payroll_period;
		const {message: period} = await frappe.db.get_value("Payroll Cycle", selected, ["from_date", "to_date"]);
		if (frm.doc.payroll_period !== selected || !period) return;
		const start = moment(period.from_date);
		if (start.date() === 1 && start.clone().endOf("month").format("YYYY-MM-DD") === period.to_date) {
			const old_end = frm.doc.end_date;
			const values = {start_date: period.from_date, end_date: period.to_date};
			if (!frm.doc.payment_date || frm.doc.payment_date === old_end) values.payment_date = period.to_date;
			await frm.set_value(values);
		} else {
			frappe.show_alert(__("This period covers more than one month or a partial month. Choose the payroll month's start and end dates."));
		}
	},
	async onload(frm) {
		await set_payroll_defaults(frm);
		if (frm.is_new() && !frm.doc.posting_date) frm.set_value("posting_date", frappe.datetime.get_today());
		frm.set_df_property("payroll_period", "description", __("Optional. Select a monthly period to fill payroll dates automatically."));
		frm.set_df_property("posting_date", "description", __("Defaults to today. Change only when recording payroll on another date."));
		frm.set_df_property("payment_date", "description", __("Planned payment date; defaults to the payroll end date. This does not mark payroll as paid."));
	},
	company: set_payroll_defaults,
	currency: set_payroll_defaults,
	validate: set_payroll_defaults,
	payroll_type(frm) {
		frm.trigger("refresh");
	},
	refresh(frm) {
		// Keep historical unsupported records readable, but do not offer new
		// payroll runs which the calculation service cannot process.
		frm.set_df_property('payroll_type', 'options', frm.doc.payroll_type && frm.doc.payroll_type !== 'Regular'
			? ['Regular', frm.doc.payroll_type].join('\n') : 'Regular');
		frm.set_df_property('payroll_type', 'description', __('Regular monthly payroll only. Use Final settlement for employee exits.'));
		frm.set_intro(__("Calculate regular monthly salaries here. Use Employee Separation for exit clearance and final settlement based on the submitted final-month salary slip."), "blue");
		if (frm.doc.end_date && frm.doc.end_date >= frappe.datetime.get_today()) {
			frm.set_intro(__("This month has not ended. Only a configured demo site can preview salary slips; submission and payment remain blocked until month end."), "orange");
		}
		if (frm.doc.payroll_type && frm.doc.payroll_type !== "Regular") {
			frm.clear_custom_buttons();
			if (frm.doc.payroll_type === "Full and Final") {
				frm.set_intro(__("Use Employee Separation to combine the final-month salary slip with reviewed additions, deductions and exit clearance."), "blue");
				frm.add_custom_button(__("Open Final Settlements"), () => frappe.set_route("List", "Employee Separation"));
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
			frappe.db.get_value("Company Payroll Settings", frm.doc.company, "maker_checker_required")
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
				frappe.call({
					method: "sr_hrms.api.payroll.create_replacement",
					args: {payroll_entry: frm.doc.name},
					freeze: true,
				}).then((response) => {
					frappe.set_route("Form", "Payroll Entry", response.message);
				});
			});
		}
	},
});

async function set_payroll_defaults(frm) {
	const values = {};
	if (!frm.doc.payroll_frequency) values.payroll_frequency = "Monthly";
	if (frm.doc.company) {
		const company = frm.doc.company;
		const {message} = await frappe.db.get_value("Company", company, "default_currency");
		if (frm.doc.company !== company) return;
		const currency = message?.default_currency;
		if (currency) {
			if (!frm.doc.currency) values.currency = currency;
			if ((frm.doc.currency || currency) === currency && Number(frm.doc.exchange_rate) !== 1) {
				values.exchange_rate = 1;
			}
		}
	}
	if (Object.keys(values).length) await frm.set_value(values);
}

frappe.ui.form.on("Payroll Entry", {onload(frm) { if(frm.is_new()) frm.doc.custom_sr_managed=1; }});
