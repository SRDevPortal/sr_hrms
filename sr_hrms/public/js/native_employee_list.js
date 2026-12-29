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
        if (frappe.session.user === 'Administrator' || ['HR HRO', 'Admin HRO'].some(r => frappe.user.has_role(r))) {
            listview.page.add_inner_button(__('Employee 360°'), () => {
                const selected = listview.get_checked_items();
                if (selected.length > 1) return frappe.msgprint(__('Select one employee at a time.'));
                frappe.set_route('employee-360', ...(selected.length ? [selected[0].name] : []));
            });
        }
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
                        ? __('Sync includes enabled system users. Administrator, Guest and website accounts are excluded. Existing employees and access are preserved; new employees are Pending Onboarding. With identity-only sync enabled, new profiles have No access until Admin explicitly assigns HRMS access. Other app roles, passwords and login status remain unchanged.')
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

// HRMS_EMPLOYEE_DIRECTORY_START
// This presentation-only enhancement can also be installed as an Employee List
// Client Script on a site awaiting an asset deployment. The guard prevents double wiring.
(() => {
    const settings = frappe.listview_settings.Employee || {};
    if (settings.hrms_directory) return;
    const esc = value => String(value ?? '').replace(/[&<>"']/g, c =>
        ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
    const required = [
        ['custom_sr_gender', 'Gender'], ['employment_type', 'Employment type'],
        ['date_of_birth', 'Date of birth'], ['date_of_joining', 'Joining date'],
        ['department', 'Department'], ['designation', 'Designation'],
    ];
    const missing = doc => required.filter(([key]) => !doc[key]).map(([, label]) => __(label));
    const identity = doc => {
        const name = doc.employee_name || doc.name || '';
        const initials = name.trim().split(/\s+/).slice(0, 2).map(s => s[0] || '').join('').toUpperCase();
        return `<span class="hrms-person-avatar" aria-hidden="true">${esc(initials)}</span>
            <span class="hrms-person-text"><span class="hrms-person-name">${esc(name)}</span>
            <span class="hrms-person-code">${esc(doc.employee_number || doc.name)}</span></span>`;
    };
    const profile = doc => {
        const fields = missing(doc);
        return fields.length
            ? `<span class="hrms-profile-gap" title="${esc(fields.join(', '))}">${esc(__('{0} missing', [fields.length]))}</span>
                <span class="hrms-cell-sub" title="${esc(fields.join(', '))}">${esc(fields.join(', '))}</span>`
            : `<span class="hrms-profile-complete">${esc(__('Details complete'))}</span>
                <span class="hrms-cell-sub">${esc(doc.employment_type || '')}</span>`;
    };
    // Expose pure rendering helpers for regression checks, not a new data API.
    settings.hrms_directory = {missing, identity, profile};
    settings.add_fields = [...new Set([...(settings.add_fields || []), 'employee_name',
        'employee_number', 'custom_sr_status', 'status', 'department', 'designation',
        'user_id', ...required.map(([key]) => key)])];
    settings.formatters = {...settings.formatters,
        department: (value, df, doc) => `<span class="hrms-cell-main" title="${esc(value)}">${esc(value || __('Not assigned'))}</span>
            <span class="hrms-cell-sub" title="${esc(doc.designation)}">${esc(doc.designation || __('No designation'))}</span>`,
        user_id: value => value
            ? `<span class="hrms-cell-main hrms-login" title="${esc(value)}">${esc(value)}</span><span class="hrms-cell-sub">${esc(__('Linked account'))}</span>`
            : `<span class="hrms-profile-gap">${esc(__('Not linked'))}</span>`,
        employment_type: (value, df, doc) => profile(doc),
    };
    const css = `
        .hrms-employee-directory .layout-side-section{display:none}
        .hrms-employee-directory .layout-main-section-wrapper{flex:0 0 100%;max-width:100%;width:100%}
        .hrms-directory-head{padding:12px 16px 0;margin-bottom:8px;border-bottom:1px solid var(--border-color,#e5e9f0)}
        .hrms-directory-top{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:8px}
        .hrms-directory-kicker{color:var(--primary,#3459db);font-size:10px;font-weight:700;letter-spacing:1.5px;text-transform:uppercase;margin-bottom:7px}
        .hrms-directory-head h2{font-size:16px;font-weight:650;letter-spacing:-.5px;margin:0 0 6px;color:var(--text-color)}
        .hrms-directory-head p{color:var(--text-muted);font-size:12px;margin:0;line-height:1.6}
        .hrms-directory-loaded{font-size:12px;white-space:nowrap;border:1px solid var(--border-color);border-radius:18px;padding:7px 12px;color:var(--text-muted);margin-top:0}
        .hrms-directory-tabs{display:flex;gap:6px;flex-wrap:wrap}
        .hrms-directory-tab{background:none;border:0;border-bottom:3px solid transparent;color:var(--text-muted);padding:10px 13px;font-size:12px;font-weight:550;cursor:pointer}
        .hrms-directory-tab[aria-pressed="true"]{color:var(--primary,#3459db);border-bottom-color:var(--primary,#3459db);background:var(--control-bg,#f5f7fb);border-radius:7px 7px 0 0}
        .hrms-directory-tab:focus-visible{outline:2px solid var(--primary);outline-offset:-2px}
        .hrms-employee-directory .list-row,
        .hrms-employee-directory .list-row-head{display:flex;align-items:center;gap:12px;padding:10px 12px!important}
        .hrms-employee-directory .list-row{min-height:68px}
        .hrms-employee-directory .list-row-head{min-height:42px;font-size:11px;color:var(--text-muted)}
        .hrms-employee-directory .list-row>.level-left,
        .hrms-employee-directory .list-row-head>.list-header-subject{display:grid!important;grid-template-columns:minmax(210px,1.4fr) minmax(145px,.9fr) minmax(130px,1fr) minmax(160px,1.35fr) minmax(120px,.9fr);gap:12px;flex:1 1 0!important;min-width:0;width:auto!important}
        .hrms-employee-directory .list-row-col{min-width:0!important;width:auto!important;max-width:none!important;margin:0!important;padding:0!important}
        .hrms-employee-directory .list-subject{display:flex!important;justify-content:flex-start!important;align-items:center;gap:12px}
        .hrms-employee-directory .list-subject>.select-like{display:flex!important;flex:0 0 14px!important;width:14px!important;min-width:14px!important;margin:0!important}
        .hrms-employee-directory .list-subject input[type=checkbox]{flex:0 0 14px!important;width:14px!important;min-width:14px!important;height:14px!important;margin:0!important;position:static!important;opacity:1!important}
        .hrms-employee-directory .list-subject>span:not(.select-like){display:block!important;flex:1 1 0!important;min-width:0;margin:0!important;text-align:left!important}
        .hrms-employee-directory .list-subject a{display:flex!important;justify-content:flex-start!important;align-items:center;gap:10px;min-width:0;max-width:100%;text-decoration:none}
        .hrms-person-avatar{display:inline-flex;align-items:center;justify-content:center;flex:0 0 34px;height:34px;border-radius:10px;background:var(--control-bg,#eef2fc);color:var(--primary,#3459db);font-size:12px;font-weight:650}
        .hrms-person-text{display:block;min-width:0}
        .hrms-person-name{display:block;font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
        .hrms-person-code,.hrms-cell-sub{display:block;color:var(--text-muted);font-size:11px;font-weight:400;line-height:1.6;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:3px}
        .hrms-cell-main{display:block;font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
        .hrms-profile-gap{color:var(--orange-600,#9b6200);font-size:11px;font-weight:600}
        .hrms-profile-complete{color:var(--green-600,#21845b);font-size:11px;font-weight:550}
        .hrms-employee-directory .list-row>.level-right,
        .hrms-employee-directory .list-row-head>.level-right{flex:0 0 112px!important;width:112px!important;min-width:112px!important;margin:0!important}
        .hrms-employee-directory .list-row-activity{margin:0!important;width:100%;justify-content:flex-end}
        .hrms-employee-directory .list-row-activity>.mx-2,
        .hrms-employee-directory .list-row-activity>.modified,
        .hrms-employee-directory .list-row-activity>.comment-count,
        .hrms-employee-directory .list-row-activity>.list-row-like,
        .hrms-employee-directory .list-liked-by-me{display:none!important}
        .hrms-employee-directory .list-row:hover{background:var(--control-bg,#f7f9fc)}
        @media(max-width:1200px){
            .hrms-employee-directory .list-row>.level-left,.hrms-employee-directory .list-row-head>.list-header-subject{grid-template-columns:minmax(190px,1.4fr) minmax(145px,1fr) minmax(120px,1fr) minmax(110px,.9fr)}
            .hrms-employee-directory .list-row-col:nth-child(4){display:none!important}
        }
        @media(max-width:767px){
            .hrms-directory-head{padding:12px 10px 0}
            .hrms-directory-tab{padding:9px 10px}
            .hrms-employee-directory .list-row>.level-left,.hrms-employee-directory .list-row-head>.list-header-subject{display:flex!important}
            .hrms-employee-directory .list-subject{flex:1!important}
            .hrms-employee-directory .list-row-col.hidden-xs{display:none!important}
            .hrms-employee-directory .list-row>.level-right,.hrms-employee-directory .list-row-head>.level-right{flex-basis:90px!important;min-width:90px!important;width:90px!important}
        }`;
    function install(view) {
        if (!view.$result?.length || view.__hrms_directory_ready || typeof document === 'undefined') return;
        view.__hrms_directory_ready = true;
        if (!document.getElementById('hrms-employee-directory-style')) {
            const style = document.createElement('style');
            style.id = 'hrms-employee-directory-style'; style.textContent = css;
            document.head.appendChild(style);
        }
        $(view.page.wrapper).addClass('hrms-employee-directory');
        const fields = [['department', 'Department / role'], ['user_id', 'Linked login'], ['employment_type', 'Profile details']];
        const columns = fields.map(([fieldname, label]) => {
            const df = frappe.meta.get_docfield('Employee', fieldname);
            return df && {type: 'Field', df: {...df, label: __(label)}};
        }).filter(Boolean);
        view.columns = [view.columns[0], {type: 'Status'}, ...columns];
        const originalSubject = view.get_subject_element;
        view.get_subject_element = function (doc, title) {
            const node = originalSubject.call(this, doc, title);
            const link = node.querySelector('a[data-name]');
            if (link) { link.innerHTML = identity(doc); link.title = doc.employee_name || doc.name; }
            return node;
        };
        view.render_header(true);
        const statuses = ['', 'Active', 'Pending Onboarding', 'On Leave', 'Suspended', 'Exited'];
        view.$hrms_directory = $(`<section class="hrms-directory-head" aria-label="${esc(__('Employee directory'))}">
            <div class="hrms-directory-top"><h2>${esc(__('Employee directory'))}</h2>
            <span class="hrms-directory-loaded" aria-live="polite"></span></div>
            <div class="hrms-directory-tabs" role="group" aria-label="${esc(__('Filter by employee status'))}">
            ${statuses.map(status => `<button type="button" class="hrms-directory-tab" data-status="${esc(status)}" aria-pressed="false">${esc(__(status || 'All employees'))}</button>`).join('')}</div></section>`);
        view.$result.closest('.layout-main-section').prepend(view.$hrms_directory);
        view.$hrms_directory.on('click', '.hrms-directory-tab', async function () {
            const status = this.dataset.status;
            await view.filter_area.remove('custom_sr_status');
            if (status) await view.filter_area.add([['Employee', 'custom_sr_status', '=', status]]);
            else await view.refresh();
        });
    }
    const previousLoad = settings.onload;
    settings.onload = function (view) { previousLoad?.call(this, view); install(view); };
    const previousRefresh = settings.refresh;
    settings.refresh = function (view) {
        previousRefresh?.call(this, view); install(view);
        if (!view.$hrms_directory) return;
        const filters = view.filter_area?.get() || [];
        const current = filters.find(f => f[1] === 'custom_sr_status' && f[2] === '=');
        const otherStatus = filters.some(f => f[1] === 'custom_sr_status' && f[2] !== '=');
        view.$hrms_directory.find('.hrms-directory-tab').each(function () {
            this.setAttribute('aria-pressed', String(!otherStatus && this.dataset.status === (current?.[3] || '')));
        });
        view.$hrms_directory.find('.hrms-directory-loaded').text(__('{0} profiles loaded', [view.data?.length || 0]));
    };
    frappe.listview_settings.Employee = settings;
})();
