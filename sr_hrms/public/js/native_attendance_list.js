(() => {
    const settings = frappe.listview_settings['Attendance'] || {};
    settings.add_fields = [...new Set([...(settings.add_fields || []),
        'attendance_status', 'processing_status', 'working_hours', 'overtime_minutes', 'remarks'])];
    settings.hide_name_column = true;
    const onload = settings.onload;
    settings.onload = function (listview) {
        onload?.call(this, listview);
        listview.list_view_settings.total_fields = 8;
        listview.setup_columns();
        const labels = {attendance_date: 'Date', attendance_status: 'Attendance',
            working_hours: 'Hours', overtime_minutes: 'OT', processing_status: 'Processing'};
        listview.columns = listview.columns.map(column => column.df && labels[column.df.fieldname]
            ? {...column, df: {...column.df, label: __(labels[column.df.fieldname])}} : column);
        listview.render_header(true);
    };
    settings.get_indicator = doc => {
        const state = doc.processing_status === 'Exception' ? 'Review' :
            doc.processing_status === 'Draft' ? 'Pending' : (doc.attendance_status || doc.status);
        return [__(state), ({Review: 'red', Pending: 'orange', Present: 'green',
            'Half Day': 'orange', Absent: 'red'})[state] || 'blue',
            doc.processing_status === 'Exception' ? 'processing_status,=,Exception' :
                'attendance_status,=,' + (doc.attendance_status || doc.status)];
    };
    settings.formatters = {...settings.formatters,
        processing_status(value, df, doc) {
            const label = frappe.utils.escape_html(__(value || ''));
            const reason = frappe.utils.escape_html(doc.remarks || '');
            return `<span title="${reason}">${label}</span>`;
        },
        overtime_minutes(value) { return `${frappe.utils.escape_html(String(value || 0))} min`; }
    };
    frappe.listview_settings['Attendance'] = settings;
})();
