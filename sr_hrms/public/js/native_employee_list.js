(() => {
    const settings = frappe.listview_settings['Employee'] || {};
    // The directory includes onboarding and historical employees. Attendance
    // and payroll retain their own active-employee eligibility checks.
    settings.filters = [];
    settings.button = {
        show: () => frappe.session.user === 'Administrator' || ['Admin HRO', 'HR HRO'].some(r => frappe.user.has_role(r)),
        get_label: () => __('Employee File'),
        get_description: doc => __('View HR history for {0}', [doc.employee_name || doc.name]),
        action: doc => sr_hrms.open_employee_file(doc.name),
    };
    settings.add_fields = [...new Set([...(settings.add_fields || []), 'custom_sr_status'])];
    settings.get_indicator = doc => [__(doc.custom_sr_status || 'Pending Onboarding'),
        ({Active: 'green', 'On Leave': 'orange', Exited: 'gray', Suspended: 'red'})[doc.custom_sr_status] || 'blue',
        'custom_sr_status,=,' + (doc.custom_sr_status || 'Pending Onboarding')];
    const original = settings.onload;
    settings.onload = function (listview) {
        original?.call(this, listview);
        const ownedAccess = Boolean(frappe.boot.employee_owned_hrms_access);
        const canSync = frappe.session.user === 'Administrator' || frappe.user.has_role('Admin HRO') ||
            (ownedAccess ? frappe.boot.hrms_system_admin : frappe.user.has_role('HR HRO'));
        if (!canSync) return;
        listview.page.add_inner_button(__('Sync Users'), async () => {
            const api = 'sr_hrms.api.bulk_employee_sync.';
            const summary = (await frappe.call({method: api + 'preview', type: 'GET'})).message;
            let timer;
            const dialog = new frappe.ui.Dialog({
                title: __('Sync Users to Employees'),
                fields: [{fieldtype: 'HTML', fieldname: 'progress'}],
                primary_action_label: __('Sync All Users'),
                primary_action: async () => {
                    dialog.get_primary_btn().prop('disabled', true);
                    try {
                        render((await frappe.call({method: api + 'start', type: 'POST'})).message);
                        poll();
                    } catch (e) { dialog.get_primary_btn().prop('disabled', false); }
                },
                onhide: () => clearTimeout(timer),
            });
            const esc = value => frappe.utils.escape_html(String(value));
            const render = state => {
                const active = ['queued', 'running'].includes(state.status);
                dialog.get_primary_btn().prop('disabled', active);
                let html = `<p>${__('Total eligible users')}: <b>${summary.total}</b> · ${__('Already linked')}: <b>${summary.already_linked}</b> · ${__('Pending mapping')}: <b>${summary.pending}</b></p>
                    <p>${ownedAccess
                        ? __('Sync includes system users, including disabled accounts. Administrator, Guest and website accounts are excluded. Existing employees and access are preserved; new employees are Pending Onboarding. Other app roles, passwords and login status remain unchanged.')
                        : __('Sync runs in the background. Existing profiles are reused. New profiles are Pending Onboarding. HR/Admin HRO, disabled and website accounts are excluded.')}</p>`;
                if (state.status !== 'idle') {
                    html += `<p><b>${esc(__(state.status))}</b> — ${Number(state.processed || 0)} / ${Number(state.total || 0)}</p>
                        <p>${__('Created')}: ${Number(state.created || 0)} · ${__('Linked')}: ${Number(state.linked || 0)} · ${__('Skipped')}: ${Number(state.skipped || 0)} · ${__('Failed')}: ${Number(state.failed || 0)}</p>`;
                    if (state.status === 'interrupted') html += `<p>${__('Sync was interrupted. Run it again to continue safely.')}</p>`;
                    if (state.failed) html += `<p>${__('Review failed mappings in Error Log; up to 50 failures are shown below. You can safely retry.')}</p>`;
                    for (const row of state.errors || []) html += `<p>${esc(row.user)}: ${esc(row.reason)}</p>`;
                }
                dialog.fields_dict.progress.$wrapper.html(html);
                return active;
            };
            const poll = async () => {
                clearTimeout(timer);
                try {
                    const state = (await frappe.call({method: api + 'status', type: 'GET'})).message;
                    if (render(state)) timer = setTimeout(poll, 2500);
                    else listview.refresh();
                } catch (e) { dialog.get_primary_btn().prop('disabled', false); }
            };
            dialog.show();
            render({status: 'idle'});
            poll();
        });
    };
    frappe.listview_settings['Employee'] = settings;
})();
