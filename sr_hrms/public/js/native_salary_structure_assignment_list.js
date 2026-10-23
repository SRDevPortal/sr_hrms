frappe.listview_settings['Salary Structure Assignment'] = {
    add_fields: ['status', 'from_date', 'to_date', 'monthly_gross', 'salary_structure'],
    has_indicator_for_draft: true,
    hide_name_column: true,
    onload(listview) {
        // Native responsive truncation otherwise spends the available columns
        // on duplicate employee/company identifiers and hides pay/effectivity.
        listview.columns = listview.columns.filter(column => ['Subject', 'Tag', 'Status'].includes(column.type))
            .concat(['salary_structure', 'monthly_gross', 'from_date', 'to_date'].map(fieldname => ({
                type: 'Field', df: frappe.meta.get_docfield('Salary Structure Assignment', fieldname),
            })));
        listview.render_header(true);
    },
    get_indicator(doc) {
        let label = doc.status || 'Draft';
        let color = {Active: 'green', Approved: 'green', 'Pending Approval': 'orange', Rejected: 'red'}[label] || 'gray';
        const today = frappe.datetime.get_today();
        if (['Active', 'Approved'].includes(label)) {
            if (doc.from_date > today) { label = 'Approved - starts ' + doc.from_date; color = 'blue'; }
            else if (doc.to_date && doc.to_date < today) { label = 'Ended - ' + doc.to_date; color = 'gray'; }
            else label = 'Active salary';
        }
        return [__(label), color, 'status,=,' + doc.status];
    },
};
