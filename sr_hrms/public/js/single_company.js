// Single-company defaults complement server validation; they do not grant access.
frappe.provide("sr_hrms");
frappe.realtime.on('sr_hrms_branding_changed', () => {
    if (!frappe.boot?.hro_company) return;
    frappe.call('sr_hrms.app_launcher.get_branding').then(({message}) => {
        if (!message?.title) return;
        frappe.boot.hro_company_name = message.title;
        $('.bp-sidebar .bp-company-name').text(message.title);
        $('.bp-sidebar .bp-brand-mark').text(message.title.slice(0, 1));
        if (sr_hrms.is_hro_route?.()) document.title = message.title;
    });
});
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
