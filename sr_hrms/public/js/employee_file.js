(() => {
    const esc = value => frappe.utils.escape_html(String(value ?? ''));
    const allowed = () => frappe.session.user === 'Administrator' || ['Admin HRO', 'HR HRO'].some(r => frappe.user.has_role(r));
    frappe.provide('sr_hrms');
    sr_hrms.open_employee_file = async employee => {
        const d = new frappe.ui.Dialog({title: __('Employee File'), size: 'extra-large', fields: [{fieldtype: 'HTML', fieldname: 'archive'}]});
        d.$wrapper.addClass('employee-file-dialog');
        const root = d.fields_dict.archive.$wrapper;
        root.html('<p role="status">Loading employee history…</p>'); d.show();
        try {
            const data = (await frappe.call({method: 'sr_hrms.services.employee_file.get_file', args: {employee}})).message;
            const e = data.employee;
            d.set_title(__('Employee File') + ' · ' + e.employee_name);
            const colors = status => /cancel|reject|withdraw|inactive|exited/i.test(status) ? 'gray' : /completed|approved|active|signed|submitted|cleared/i.test(status) ? 'green' : /pending|await|draft/i.test(status) ? 'amber' : 'blue';
            const date = value => value ? frappe.datetime.str_to_user(String(value).slice(0,10)) : 'Not recorded';
            const titles = {'Employee Appointment Letter':'Appointment / LOI', 'HR Clearance Case':'Exit clearance & relieving letter', 'Employee Separation':'Employee separation', 'HR Employee Request':'Employee request'};
            const sections = [...new Set(data.records.map(r => r.section))];
            root.html(`<style>
                .employee-file-dialog{left:0!important;width:100vw!important;max-width:100vw!important;overflow-x:hidden!important}
                .employee-file-dialog .modal-dialog{width:calc(100vw - 32px)!important;max-width:1160px!important;margin:16px auto!important}
                .employee-file-dialog .modal-content{background:#f6f8fb!important;border:0;border-radius:18px;overflow:hidden;box-shadow:0 24px 80px #152b4840}
                .employee-file-dialog .modal-header{background:white;padding:18px 24px;border-bottom:1px solid #e5eaf1}
                .employee-file-dialog .modal-body{padding:24px;max-height:calc(100dvh - 110px);overflow-y:auto}
                .ef-head{display:flex;gap:18px;align-items:center;background:#fff;padding:24px;border:1px solid #e4eaf1;border-radius:14px}
                .ef-avatar{flex:none;display:grid;place-items:center;width:64px;height:64px;border-radius:18px;background:#e9efff;color:#3654ad;font-size:25px;font-weight:700}
                .ef-person{flex:1;min-width:0}.ef-person h3{margin:4px 0 6px!important;font-size:24px!important;overflow-wrap:anywhere}.ef-eyebrow{font-size:11px;letter-spacing:1.3px;color:#6e7d91;font-weight:700;text-transform:uppercase}.ef-sub{color:#67758a;font-size:13px;overflow-wrap:anywhere}
                .ef-meta{display:flex;gap:28px;flex-wrap:wrap;margin-top:16px}.ef-meta span{display:block;color:#78869a;font-size:11px;margin-bottom:3px}.ef-meta b{font-size:13px;font-weight:500;color:#263a52}
                .ef-total{align-self:flex-start;text-align:right}.ef-total strong{display:block;font-size:27px;color:#243b5c}.ef-total small{color:#6e7d91}
                .ef-notice{color:#65758a;font-size:12px;margin:14px 2px 22px}.ef-tools{display:grid;grid-template-columns:2fr 1fr 1fr;gap:12px;margin:14px 0 18px}.ef-tools label{font-size:12px;color:#617086;margin:0}.ef-tools .form-control{margin-top:6px;background:white;height:40px;border:1px solid #dce3ed;border-radius:8px;width:100%;min-width:0}
                .ef-heading{display:flex;align-items:center;justify-content:space-between;gap:12px}.ef-heading h4{font-size:17px;margin:0}.ef-count{font-size:12px;color:#6e7d91}
                .ef-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.ef-card{display:flex;flex-direction:column;background:#fff;padding:20px;border:1px solid #e0e6ef;border-radius:12px;overflow-wrap:anywhere;transition:border-color .15s}.ef-card:hover{border-color:#91a8d4}.ef-card-top{display:flex;align-items:center;justify-content:space-between;gap:12px}.ef-category{font-size:11px;letter-spacing:.6px;text-transform:uppercase;color:#657a96;font-weight:650}.ef-card h4{font-size:16px;line-height:1.5;margin:14px 0 4px;color:#24354b}.ef-ref{color:#7c899b;font-size:11px}.ef-status{display:inline-block;padding:4px 9px;border-radius:6px;font-size:11px;line-height:1.5;font-weight:600;max-width:65%;white-space:normal}.ef-status.green{background:#e9f6ee;color:#257348}.ef-status.amber{background:#fff4db;color:#886215}.ef-status.gray{background:#edf0f4;color:#637083}.ef-status.blue{background:#eaf1fd;color:#3666a2}
                .ef-footer{margin-top:auto;padding-top:18px;display:flex;align-items:center;justify-content:space-between;gap:12px}.ef-footer small{font-size:11px;color:#7c899b}.ef-footer a{font-size:12px;font-weight:600;color:#365ab5;border:1px solid #dbe5fa;background:#f4f7ff;padding:7px 11px;border-radius:7px;text-decoration:none}.ef-footer a:hover{background:#e9efff}.ef-empty{grid-column:1/-1;text-align:center;background:#fff;border:1px dashed #ccd7e5;border-radius:12px;padding:44px 20px;color:#708197}.ef-empty h4{color:#344962}
                @media(max-width:650px){.employee-file-dialog .modal-dialog{width:calc(100vw - 16px)!important;margin:8px auto!important}.employee-file-dialog .modal-body{padding:14px}.employee-file-dialog .modal-header{padding:16px}.ef-head{padding:18px;gap:12px;flex-wrap:wrap}.ef-avatar{width:44px;height:44px;font-size:19px;border-radius:12px}.ef-person h3{font-size:19px!important}.ef-total{display:none}.ef-meta{gap:12px}.ef-tools{grid-template-columns:1fr 1fr}.ef-tools label:first-child{grid-column:1/-1}.ef-grid{grid-template-columns:1fr}.ef-card{padding:17px}}
                </style>
                <div class="ef-head"><div class="ef-avatar" aria-hidden="true">${esc(e.employee_name.trim().split(/\s+/).slice(0,2).map(n=>n[0]).join('').toUpperCase())}</div><div class="ef-person"><div class="ef-eyebrow">Employee record</div><h3>${esc(e.employee_name)}</h3><div class="ef-sub">${esc(e.name)} &middot; ${esc(e.company)} &nbsp; <span class="ef-status ${colors(e.status)}">${esc(e.status)}</span></div><div class="ef-meta"><div><span>JOINING DATE</span><b>${esc(date(e.date_of_joining))}</b></div><div><span>LAST WORKING DAY</span><b>${esc(date(e.relieving_date))}</b></div></div></div><div class="ef-total"><strong>${data.records.length}</strong><small>linked records</small></div></div>
                <p class="ef-notice">Documents and history stay available after exit. Open a record to view its details, documents and approvals.</p>
                ${data.unavailable.length ? '<p class="text-muted">Some record types are unavailable or restricted for your role.</p>' : ''}
                <div class="ef-heading"><h4>Documents & history</h4><span class="ef-count" aria-live="polite"></span></div>
                <div class="ef-tools"><label>Search<input class="form-control ef-search" aria-label="Search employee history" placeholder="Search document, reference or status"></label><label>Section<select class="form-control ef-section" aria-label="Filter employee history section"><option value="">All sections</option>${sections.map(s=>`<option>${esc(s)}</option>`).join('')}</select></label><label>Sort by<select class="form-control ef-sort" aria-label="Sort employee history"><option value="newest">Recent activity</option><option value="oldest">Oldest activity</option></select></label></div><div class="ef-grid"></div>`);
            const render = () => {
                const q = root.find('.ef-search').val().toLowerCase(), section = root.find('.ef-section').val();
                let rows = data.records.filter(r => (!section || r.section === section) && `${r.title} ${r.name} ${r.status} ${r.doctype}`.toLowerCase().includes(q));
                if (root.find('.ef-sort').val() === 'oldest') rows = [...rows].reverse();
                root.find('.ef-count').text(`${rows.length} of ${data.records.length} records`);
                root.find('.ef-grid').html(rows.length ? rows.map(r => `<article class="ef-card"><div class="ef-card-top"><span class="ef-category">${esc(r.section)}</span><span class="ef-status ${colors(r.status)}">${esc(r.status)}</span></div><h4>${esc(titles[r.title] || r.title)}</h4><div class="ef-ref">Reference: ${esc(r.name)}</div><div class="ef-footer"><small>Updated ${esc(date(r.modified))}</small><a href="${esc(r.url)}">View record &rarr;</a></div></article>`).join('') : '<div class="ef-empty"><h4>No records found</h4><p>Try another search or choose a different section.</p></div>');
            };
            root.on('click', '.ef-card a', event => {
                // Desk's route interceptor otherwise consumes query parameters.
                event.preventDefault(); event.stopPropagation();
                window.location.assign(event.currentTarget.getAttribute('href'));
            });
            root.on('input change', '.ef-search,.ef-section,.ef-sort', render); render();
        } catch (error) { root.html('<p class="text-danger">Employee file could not be loaded. Check your access and try again.</p>'); }
    };
    frappe.ui.form.on('Employee', {refresh(frm) {
        if (!frm.is_new() && allowed()) frm.add_custom_button(__('Employee File'), () => sr_hrms.open_employee_file(frm.doc.name));
    }});
})();
