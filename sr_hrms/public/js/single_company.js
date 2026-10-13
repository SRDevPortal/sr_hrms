// Single-company defaults complement server validation; they do not grant access.
frappe.provide("sr_hrms");
$(document).on("page-change", () => {
    const company = frappe.boot && frappe.boot.hro_company;
    if (!company || !frappe.query_report?.report_name?.endsWith(" HRO")) return;
    if (frappe.query_report && frappe.query_report.filters) {
        frappe.query_report.filters.forEach(filter => {
            if (filter.df.fieldname === "company") {
                filter.$wrapper.hide();
                if (filter.get_value() !== company) filter.set_value(company);
            }
        });
    }
});
