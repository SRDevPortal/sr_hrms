frappe.ui.form.on('User', {
    refresh(frm) { configure_hrms_invitation(frm); },
    hro_role(frm) { configure_hrms_invitation(frm); },
    user_type(frm) { configure_hrms_invitation(frm); }
});

function configure_hrms_invitation(frm) {
    if (frappe.boot.employee_owned_hrms_access) {
        frm.set_df_property('hro_role','hidden',1);
        return; // Other applications retain their normal User invitation flow.
    }
    const managed = Boolean(frappe.boot.hro_company &&
        (frm.doc.hro_role || (frm.doc.roles || []).some(row =>
            ['Employee HRO', 'HR HRO', 'Admin HRO'].includes(row.role))) &&
        !['Administrator', 'Guest'].includes(frm.doc.name));
    frm.set_df_property('send_welcome_email', 'read_only', managed ? 1 : 0);
    frm.set_df_property('send_welcome_email', 'description', managed
        ? __('HRMS login invitations are sent from Employee activation. Saving this User does not send a welcome email.')
        : '');
    if (managed && frm.doc.send_welcome_email) frm.set_value('send_welcome_email', 0);
}
