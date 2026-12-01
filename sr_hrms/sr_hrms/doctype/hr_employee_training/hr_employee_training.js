frappe.ui.form.on('HR Employee Training', {
    refresh(frm) {
        frm.set_intro(__('Calendar-day training tracking only. This does not change salary, attendance or probation.'), 'blue');
        if (frm.is_new() || frm.doc.status !== 'In Progress') return;
        for (const outcome of ['Completed', 'Cancelled']) {
            frm.add_custom_button(__(outcome === 'Completed' ? 'Complete training' : 'Cancel training'), () => {
                if (frm.is_dirty()) return frappe.msgprint(__('Save changes first.'));
                frappe.prompt([{fieldname:'note', fieldtype:'Small Text', label:__('Review evidence'), reqd:1}], async values => {
                    await frm.call('finish', {outcome, note:values.note});
                    await frm.reload_doc();
                }, __(outcome));
            });
        }
    }
});
