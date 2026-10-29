frappe.query_reports["Employee Joining and Exits HRO"] = {
  filters: [
    {fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company",
      default: frappe.boot?.hro_company || frappe.defaults.get_user_default("Company"), hidden: Boolean(frappe.boot?.hro_company)},
    {fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1,
      default: frappe.datetime.month_start()},
    {fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1,
      default: frappe.datetime.get_today()},
    {fieldname: "department", label: __("Department"), fieldtype: "Link", options: "Department",
      get_query: () => ({filters: {company: frappe.query_report.get_filter_value("company")}})},
    {fieldname: "event", label: __("Event"), fieldtype: "Select", options: "All\nJoined\nExited", default: "All"},
  ],
};
