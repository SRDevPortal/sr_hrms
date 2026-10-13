// Keep Frappe's User list behaviour; offer the restricted SR HRMS creation flow.
(() => {
    const settings = frappe.listview_settings.User || {};
    const originalOnload = settings.onload;
    settings.onload = function (listview) {
        originalOnload?.call(this, listview);
        if (!frappe.boot?.hro_company || frappe.boot.hro_user_type !== "Admin HRO") return;
        listview.page.add_inner_button(__("Add HRO user"), () => {
            let saving = false;
            const dialog = new frappe.ui.Dialog({
                title: __("Add HRO user"),
                fields: [
                    {fieldname: "full_name", fieldtype: "Data", label: __("Full name"), reqd: 1},
                    {fieldname: "email", fieldtype: "Data", label: __("Login email"), options: "Email", reqd: 1},
                    {fieldname: "password", fieldtype: "Password", label: __("Initial password"), reqd: 1},
                ],
                primary_action_label: __("Save user"),
                primary_action: async values => {
                    if (saving) return;
                    saving = true;
                    dialog.get_primary_btn().prop("disabled", true);
                    try {
                        await frappe.call({
                            method: "sr_hrms.single_company.save_user",
                            args: {email: values.email, full_name: values.full_name, password: values.password},
                            freeze: true,
                        });
                        dialog.hide();
                        await listview.refresh();
                        frappe.show_alert({message: __("User created. Employee HRO profile is ready for onboarding."), indicator: "green"});
                    } finally {
                        saving = false;
                        dialog.get_primary_btn().prop("disabled", false);
                    }
                },
            });
            dialog.show();
        });
    };
    frappe.listview_settings.User = settings;
})();
