frappe.query_reports["Employee Leave Balance HRO"] = {
	filters: [
		{
			fieldname: "company",
			hidden: Boolean(frappe.boot?.hro_company),
			label: __("Company HRO"),
			fieldtype: "Link",
			options: "Company HRO",
			default: frappe.defaults.get_user_default("Company HRO"),
		},
		{
			fieldname: "as_on_date",
			label: __("Allocation Active On"),
			description: __("Shows current balances for allocations active on this date, including approved future leave. This is not a historical balance snapshot."),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "employee",
			label: __("Employee HRO"),
			fieldtype: "Link",
			options: "Employee HRO",
		},
		{
			fieldname: "leave_type",
			label: __("Leave Type HRO"),
			fieldtype: "Link",
			options: "Leave Type HRO",
		},
	],
};
