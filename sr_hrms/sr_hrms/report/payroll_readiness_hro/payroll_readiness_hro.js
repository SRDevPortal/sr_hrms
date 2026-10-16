frappe.query_reports["Payroll Readiness HRO"] = {
	filters: [
		{
			fieldname: "company",
			hidden: Boolean(frappe.boot?.hro_company),
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "as_on_date",
			label: __("Payroll Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "show",
			label: __("Show"),
			fieldtype: "Select",
			options: "Not Ready\nAll Employees",
			default: "Not Ready",
		},
	],
};
