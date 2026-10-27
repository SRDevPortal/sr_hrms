frappe.ui.form.on('User', {
    refresh(frm) { configure_hrms_invitation(frm); },
    hro_role(frm) { configure_hrms_invitation(frm); },
    user_type(frm) { configure_hrms_invitation(frm); }
});

function configure_hrms_invitation(frm) {
    const managed = Boolean(frappe.boot.hro_company &&
        (frm.doc.hro_role || (frm.doc.user_type === 'System User' && frm.doc.enabled)) &&
        !['Administrator', 'Guest'].includes(frm.doc.name));
    frm.set_df_property('send_welcome_email', 'read_only', managed ? 1 : 0);
    frm.set_df_property('send_welcome_email', 'description', managed
        ? __('HRMS login invitations are sent from Employee activation. Saving this User does not send a welcome email.')
        : '');
    if (managed && frm.doc.send_welcome_email) frm.set_value('send_welcome_email', 0);
}
