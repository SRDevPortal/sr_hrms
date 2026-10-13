frappe.ui.form.on('HR Email Settings HRO', {
    refresh(frm) {
        frm.add_custom_button(__('Preview Onboarding Email'), async () => {
            if (frm.is_dirty()) {
                frappe.msgprint(__('Save your changes before previewing.'));
                return;
            }
            const result = await frm.call('preview');
            const dialog = new frappe.ui.Dialog({title: __('Onboarding Email Preview'), size: 'large',
                fields: [{fieldname: 'preview', fieldtype: 'HTML'}]});
            dialog.fields_dict.preview.$wrapper.html(result.message);
            dialog.show();
        });
    }
});
