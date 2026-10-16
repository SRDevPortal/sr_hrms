frappe.ui.form.on('Department', {
    setup(frm) {
        frm.set_query('parent_department', () => ({filters: {
            company: frm.doc.company, disabled: 0, is_group: 1,
            name: ['!=', frm.doc.name || ''],
        }}));
    },
});
