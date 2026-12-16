frappe.pages["manage-users-hro"].on_page_load = function (wrapper) {
    if (frappe.boot.employee_owned_hrms_access) {
        frappe.msgprint(__('HRMS access is managed from Employees > Actions > Change HRMS Access.'));
        frappe.set_route('List','Employee');
        return;
    }
    const page = frappe.ui.make_app_page({parent: wrapper, title: __("Manage Users"), single_column: true});
    const body = $('<div class="p-4"></div>').appendTo(page.main);
    const escape = value => frappe.utils.escape_html(String(value || ""));
    const canManageLogin = frappe.session.user === 'Administrator' || frappe.user.has_role('System Manager');
    const edit = user => {
        if (!canManageLogin) return;
        const dialog = new frappe.ui.Dialog({title: user ? __("Edit user") : __("Add user"), fields: [
            {fieldname:"email", fieldtype:"Data", label:__("Login email"), reqd:1, read_only:!!user, default:user?.name},
            {fieldname:"full_name", fieldtype:"Data", label:__("Full name"), reqd:1, default:user?.full_name},
            ...(user ? [
                {fieldname:"user_type", fieldtype:"Select", label:__("Access role"), options:["","Employee HRO","HR HRO","Admin HRO"], reqd:1, default:user.hro_role || ""},
                {fieldname:"enabled", fieldtype:"Check", label:__("Can sign in"), default:user.enabled},
            ] : []),
            {fieldname:"password", fieldtype:"Password", label:user ? __("New password (leave blank to keep current)") : __("Initial password"), reqd:!user}
        ], primary_action_label:__("Save user"), primary_action:async values => {
            await frappe.call({method:"sr_hrms.single_company.save_user", args:values, freeze:true});
            dialog.hide(); await load();
        }});
        dialog.show();
    };
    async function load() {
        const result = await frappe.call({method:"sr_hrms.single_company.get_users"});
        body.html(`<p>${__("Use Employees for HRMS profiles and access. Shared login changes require System Manager permission.")}</p><p class="text-muted">${__("Sync eligible existing users to employee profiles. Native account administration remains separate from HRMS work.")}</p><div class="table-responsive"><table class="table table-bordered"><thead><tr><th>${__("Name")}</th><th>${__("Login email")}</th><th>${__("User type")}</th><th>${__("Access")}</th><th>${__("Action")}</th></tr></thead><tbody></tbody></table></div>`);
        result.message.forEach(user => {
            const row = $(`<tr><td>${escape(user.full_name)}</td><td>${escape(user.name)}</td><td>${escape(__(user.hro_role) || __("Not enrolled in HRMS"))}</td><td>${user.enabled ? __("Enabled") : __("Disabled")}</td><td><button class="btn btn-default btn-sm">${__("Edit")}</button></td></tr>`).appendTo(body.find("tbody"));
            if (canManageLogin) row.find("button").on("click", () => edit(user));
            else if (frappe.boot.hrms_change_linked_access && user.enabled && user.name !== frappe.session.user) {
                row.find("button").text(__("Open Employee")).on("click", async () => {
                    const {message} = await frappe.db.get_value("Employee",
                        {company: frappe.boot.hro_company, user_id: user.name}, "name");
                    if (!message?.name) return frappe.msgprint(__("Link the login to an employee first."));
                    frappe.set_route("Form", "Employee", message.name);
                });
            }
            else row.find("button").remove();
        });
    }
    if (canManageLogin) page.set_primary_action(__("Add user"), () => edit());
    page.add_inner_button(__("Sync Existing Users"), async () => {
        const {message: preview} = await frappe.call({
            method: "sr_hrms.api.user_employee_sync.preview", type: "GET", freeze: true,
        });
        if (!preview.users.length) {
            frappe.msgprint(__("No eligible users need syncing. Already-linked users are skipped."));
            return;
        }
        let syncing = false;
        const updateSelection = () => {
            const count = dialog.get_value("users")?.length || 0;
            dialog.fields_dict.selection_count.$wrapper.text(
                `${__("Total eligible")}: ${preview.users.length} · ${__("Selected")}: ${count} / ${preview.users.length}`
            );
            dialog.get_primary_btn().prop("disabled", syncing || count === 0 || count > 100);
        };
        const dialog = new frappe.ui.Dialog({
            title: __("Sync Existing Users"), size: "large",
            fields: [
                {fieldtype: "HTML", fieldname: "help", options: `<p>${__("Select employee accounts to sync. New profiles will be Pending Onboarding. HR/Admin and disabled accounts are excluded.")}</p>${preview.users.length > 100 ? `<p>${__("You can sync up to 100 users at a time.")}</p>` : ""}<p>${__("Already linked")}: ${Number(preview.already_linked)}</p>`},
                {fieldtype: "HTML", fieldname: "selection_count"},
                {fieldtype: "MultiCheck", fieldname: "users", label: __("Eligible users"),
                    select_all: true, on_change: updateSelection,
                    options: preview.users.map(user => ({label: escape(`${user.full_name || user.name} (${user.name})`), value: user.name, checked: false}))},
            ],
            primary_action_label: __("Sync Selected Users"),
            primary_action: async values => {
                if (syncing) return;
                if (!values.users?.length || values.users.length > 100) {
                    frappe.msgprint(__("Select between 1 and 100 users to sync."));
                    return;
                }
                syncing = true;
                dialog.get_primary_btn().prop("disabled", true);
                try {
                    const {message: result} = await frappe.call({
                        method: "sr_hrms.api.user_employee_sync.sync",
                        args: {users: values.users}, freeze: true,
                    });
                    dialog.hide();
                    const counts = result.counts;
                    frappe.msgprint({title: __("Sync results"), message:
                        `<p>${__("Created")}: ${counts.created} · ${__("Linked")}: ${counts.linked} · ${__("Skipped")}: ${counts.skipped} · ${__("Failed")}: ${counts.failed}</p>` +
                        result.results.map(row => `<p>${escape(row.user)}: ${escape(row.status)}${row.reason ? ` — ${escape(row.reason)}` : ""}</p>`).join("")});
                    await load();
                } finally {
                    syncing = false;
                    updateSelection();
                }
            },
        });
        const usersControl = dialog.fields_dict.users;
        usersControl.select_all = (deselect = false) => {
            usersControl.selected_options = deselect ? [] : usersControl.options.slice(0, 100).map(user => user.value);
            usersControl.refresh_input();
            updateSelection();
        };
        if (preview.users.length > 100) {
            usersControl.$select_buttons.find(".select-all").text(__("Select first 100"));
        }
        dialog.show();
        updateSelection();
    });
    page.add_inner_button(__("Company Settings"), () => frappe.set_route("Form", "Company", frappe.boot.hro_company));
    page.add_inner_button(__("Refresh"), load);
    load();
};
