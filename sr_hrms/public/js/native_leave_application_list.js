frappe.listview_settings['Leave Application'] = {
    add_fields: ['status', 'leave_type', 'from_date', 'to_date', 'total_leave_days'],
    has_indicator_for_draft: true,
    has_indicator_for_cancelled: true,
    hide_name_column: true,
    onload(listview) {
        listview.page.main.addClass('hrms-leave-status-list');
        listview.columns = [listview.columns.find(column => column.type === 'Subject'), {type: 'Status'}]
            .concat(['leave_type', 'from_date', 'to_date', 'total_leave_days'].map(fieldname => ({
                type: 'Field', df: frappe.meta.get_docfield('Leave Application', fieldname),
            })));
        listview.render_header(true);
    },
    get_indicator(doc) {
        const status = doc.docstatus === 2 ? 'Cancelled' : (doc.status || 'Draft');
        return [__(status), {Approved: 'green', 'Pending Approval': 'orange', Rejected: 'red',
            Cancelled: 'gray', Draft: 'gray', Open: 'orange'}[status] || 'gray',
            doc.docstatus === 2 ? 'docstatus,=,2' : 'status,=,' + status];
    },
};
