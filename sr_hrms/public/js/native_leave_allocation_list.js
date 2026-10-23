frappe.listview_settings['Leave Allocation'] = {
    add_fields: ['status', 'custom_sr_managed', 'from_date', 'to_date', 'leave_type', 'balance_leaves'],
    has_indicator_for_draft: true,
    has_indicator_for_cancelled: true,
    hide_name_column: true,
    onload(listview) {
        listview.page.main.addClass('hrms-leave-status-list');
        listview.columns = [listview.columns.find(column => column.type === 'Subject'), {type: 'Status'}]
            .concat(['leave_type', 'balance_leaves', 'from_date', 'to_date'].map(fieldname => ({
                type: 'Field', df: frappe.meta.get_docfield('Leave Allocation', fieldname),
            })));
        listview.render_header(true);
        $('<div class="alert alert-info" role="note"></div>')
            .text(__('Allocations grant leave balance; they are not leave requests awaiting approval. Use Leave Requests to review Pending Approval, Approved and Rejected requests.'))
            .prependTo(listview.page.main);
        listview.page.add_inner_button(__('Leave Requests'), () => frappe.set_route('List', 'Leave Application'));
    },
    get_indicator(doc) {
        if (doc.docstatus === 2) return [__('Cancelled'), 'red', 'docstatus,=,2'];
        if (!doc.custom_sr_managed && doc.docstatus === 0) return [__('Draft'), 'orange', 'docstatus,=,0'];
        if (doc.status === 'Closed') return [__('Closed'), 'gray', 'status,=,Closed'];
        const today = frappe.datetime.get_today();
        if (doc.to_date && doc.to_date < today) return [__('Expired'), 'gray', 'to_date,<,' + today];
        if (doc.from_date > today) return [__('Granted - upcoming'), 'blue', 'from_date,>,' + today];
        return [__('Active allocation'), 'green', 'docstatus,=,1'];
    },
};
