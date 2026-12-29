frappe.ui.form.handlers["Salary Structure Assignment"] = {};
frappe.ui.form.on("Salary Structure Assignment", {
	async employee(frm) { await load_salary_payment_defaults(frm); },
	async from_date(frm) { await load_salary_payment_defaults(frm); },
	async manage_payroll_profile(frm) { if (frm.doc.manage_payroll_profile) await load_salary_payment_defaults(frm); },
	refresh(frm) {
        show_salary_cost_help(frm);
        setup_pf_override_toggle(frm);
        render_full_salary_breakdown(frm);
        render_company_pf_summary(frm);
        if (frm.is_new() && !frm._unified_setup) { frm._unified_setup = true; frm.set_value("manage_payroll_profile", 1); }
		frm.set_intro();
		const guidance = {
			Draft: "Save to activate this salary setup. No separate approval is required.",
			Rejected: "Update and save to activate this salary setup.",
			"Pending Approval": "Save to activate this existing salary setup. No separate approval is required.",
			Approved: "Salary approved for the dates below. Monthly payslips are created through Payroll Entry.",
			Active: "This salary applies for the dates below. Monthly payslips are created through Payroll Entry.",
		};
		if (!frm.is_new()) {
			frm.set_intro(__(guidance[frm.doc.status] || "Review the salary details and current status below."), "blue");
			frm.page.set_indicator(__(frm.doc.status || 'Draft'), ['Active','Approved'].includes(frm.doc.status) ? 'green' : 'orange');
		}
		if (frm.is_new() || frm.is_dirty()) return;
		if (frappe.session.user !== "Administrator" && !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO")) && !frappe.user.has_role("Accounts Manager HRO")) return;
		if (["Draft", "Rejected", "Pending Approval"].includes(frm.doc.status)) {
            frm.add_custom_button(__("Activate Salary Setup"), () => sr_hrms.run_request_action(frm, "activate_salary_setup"));
        }
		if (["Active", "Approved"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Retire"), () => sr_hrms.run_request_action(frm, "retire"));
		}
	}
});

function show_salary_cost_help(frm) {
    if (['Both shares from salary','Employer share paid extra'].includes(frm.doc.pf_cost_mode)) {
        frm.set_df_property?.('salary_basis', 'description', 'Choose Monthly Gross and enter the monthly amount before PF. The PF section decides whether employer PF is recovered from this amount or paid extra by the company.');
        return;
    }
    frm.set_df_property?.('salary_basis', 'description', frm.doc.salary_basis === 'Annual CTC' ?
        'Employer PF is included in the agreed CTC. Gross is calculated after employer contributions; employee PF is then deducted from gross. For a monthly CTC agreement, enter monthly CTC x 12 in Annual CTC.' :
        'Only employee PF is deducted from this monthly gross. Employer PF is paid by the company in addition to this amount and shown separately in total CTC. Select Annual CTC if employer PF must fit inside the agreed amount.');
}

// Presentation only: the existing method remains the single persisted source of truth.
function setup_pf_override_toggle(frm) {
    const field = frm.fields_dict?.pf_override_method;
    if (!field) return;
    let box = field.$wrapper.parent().children('.sr-pf-override-toggle');
    if (!box.length) box = $('<div class="sr-pf-override-toggle"></div>').insertBefore(field.$wrapper);
    if (['Both shares from salary','Employer share paid extra'].includes(frm.doc.pf_cost_mode)) {
        box.hide();
        for (const name of ['pf_override_method','pf_override_rate','pf_override_amount','pf_override_wage_limit']) frm.toggle_display(name, false);
        return;
    }
    box.show();
    const enabled = (frm.doc.pf_override_method || 'Company Rule') !== 'Company Rule' || frm.__editing_pf_override;
    box.html(`<label><input type="checkbox" ${enabled ? 'checked' : ''}> ${__('Override PF for this employee')}</label><p class="text-muted">${__('By default, PF follows the selected template. Enable only for an employee-specific exception.')}</p>`);
    box.find('input').prop('disabled', !!frm.is_read_only?.()).on('change', async function() {
        frm.__editing_pf_override = this.checked;
        if (!this.checked) await frm.set_value('pf_override_method', 'Company Rule');
        setup_pf_override_toggle(frm);
    });
    frm.toggle_display('pf_override_method', !!enabled);
}

function full_salary_breakdown_html(data) {
    const esc = value => frappe.utils.escape_html(String(value ?? ''));
    const money = value => value == null ? __('At payroll') : format_currency(value, data.currency);
    const warnings = (data.warnings || []).map(item => `<div class="alert alert-warning" role="alert">${esc(item.message)}</div>`).join('');
    const groups = [...new Set(data.lines.map(line => line.category))];
    const sections = groups.map(category => `<h5>${esc(category === 'Earning' ? 'Employee earnings' : category)}</h5><div class="table-responsive"><table class="table table-bordered"><thead><tr><th>Component</th><th>Calculation / rule</th><th>Monthly amount</th></tr></thead><tbody>${data.lines.filter(line => line.category === category).map(line => `<tr><td>${esc(line.label)}</td><td><code>${esc(line.calculation)}</code>${line.rule ? `<br><a href="/app/payroll-rule/${encodeURIComponent(line.rule)}">View configured rule</a>` : ''}${line.detail !== line.calculation ? `<br><small>${esc(line.detail)}</small>` : ''}${line.pf_wages != null ? `<br><small>PF wage base amount: ${money(line.pf_wages)}</small>` : ''}${line.pf_cap != null ? `<br><small>Maximum monthly contribution for this share: ${money(line.pf_cap)}</small>` : ''}</td><td>${money(line.amount)}</td></tr>`).join('')}</tbody></table></div>`).join('');
    const totals = [['gross','Gross earnings'], ['deductions','Employee deductions'], ['employer','Employer contributions'], ['ctc','Monthly CTC'], ['net','Estimated take-home']];
    return `${warnings}<h4>Salary breakdown${data.incomplete ? ' (partial estimate)' : ''}</h4><p>Full payable month using rules effective on ${esc(data.on_date)}. Attendance, arrears, leave encashment, tax adjustments and other payroll-period benefits can change the final payslip.</p>${sections}<table class="table table-bordered">${totals.map(([key,label]) => `<tr><th>${label}</th><td>${money(data.totals[key])}</td></tr>`).join('')}</table><p>Gross minus total deductions (including employer cost recovery), plus reimbursements = take-home. Gross + employer contributions minus employer cost recovery = CTC. Employee and employer contributions remain separate.</p>${data.notices.map(note => `<p class="sr-pf-notice">${esc(note)}</p>`).join('')}`;
}

function statutory_configuration_html(data, doc) {
    const esc = value => frappe.utils.escape_html(String(value ?? ''));
    const link = (name, label) => `<a href="/app/payroll-rule/${encodeURIComponent(name)}">${esc(label)}</a>`;
    const groups = [['PF', data.policies || []], ['ESIC', data.esi_policies || []]];
    const eligibilityWarning = (data.esi_policies || []).filter(r => r.eligibility_configured === false).map(r => `<p class="text-danger">${link(r.name, r.side + ' ESIC')}: eligibility is missing. Create and activate a corrected rule version before payroll for ESIC-covered employees.</p>`).join('');
    return eligibilityWarning + `<h5>Configure salary, PF and ESIC</h5><p>${doc.salary_structure ? `<a href="/app/salary-structure/${encodeURIComponent(doc.salary_structure)}">Open salary template</a> — configure Basic, HRA and Other Allowance using its earning rules.` : 'Select a salary template first.'}</p>` +
        groups.map(([label, rules]) => `<h6>${label} rules effective on ${esc(doc.from_date)}</h6>${rules.length ? '<ul>' + rules.map(rule => `<li>${link(rule.name, rule.side)}: ${esc(rule.method === 'Formula' ? rule.formula : (rule.base || 'Configured base') + ' × ' + rule.rate + '%')}${label === 'ESIC' ? '; eligibility: ' + esc(rule.eligibility || 'Check inline formula; an explicit eligibility condition is required') : ''}${label === 'ESIC' && rule.side === 'Employer' ? '; ' + (doc.esi_cost_mode === 'Both shares from salary' ? 'employer cost included in salary' : doc.esi_cost_mode === 'Employer share paid extra' ? 'employer share paid extra' : rule.recover_from_salary ? 'salary cost recovery configured: ' + esc(rule.recovery_component) : 'employer contribution paid separately') : ''}</li>`).join('') + '</ul>' : '<p>No matching rules in this template. Add approved employee/employer rules before expecting a calculation.</p>'}`).join('') +
        '<p>Use dated Payroll Rule versions to configure rates, wage bases and applicable limits. PF and ESIC cost sharing are selected independently. New assignments default to both shares from salary. ESIC applicability is controlled by the payroll profile; cost sharing does not override eligibility.</p>';
}

function salary_preview_error(error) {
    const payload = error?.responseJSON || error || {};
    try {
        const messages = JSON.parse(payload._server_messages || '[]');
        const first = typeof messages[0] === 'string' ? JSON.parse(messages[0]) : messages[0];
        if (first?.message) return String(first.message).replace(/<[^>]*>/g, '');
    } catch (_) { /* Fall back to a readable error, never render server HTML. */ }
    return String(payload.message || 'Check salary amount, salary basis and effective payroll rules.');
}

function salary_breakdown_box(frm) {
    const field = frm.fields_dict?.salary_breakdown;
    if (field?.$wrapper) return field.$wrapper;
    // Compatibility while assets and schema are deployed in separate steps.
    const anchor = (frm.fields_dict?.monthly_gross || frm.fields_dict?.change_reason)?.$wrapper?.closest('.form-section');
    if (!anchor?.length) return null;
    let box = anchor.parent().children('.sr-full-salary-breakdown');
    if (!box.length) box = $('<div class="sr-full-salary-breakdown"></div>').insertAfter(anchor);
    return box;
}

async function render_full_salary_breakdown(frm) {
    const box = salary_breakdown_box(frm);
    if (!box) return;
    const key = JSON.stringify(frm.doc);
    frm.__salary_preview_key = key;
    box.html('<p class="text-muted">Loading salary breakdown...</p>');
    if (!frm.doc.employee || !frm.doc.salary_structure || !frm.doc.from_date) { box.html('<p>Select employee, salary template and start date to see the breakdown.</p>'); return; }
    const amount = frm.doc.salary_basis === 'Annual CTC' ? frm.doc.annual_ctc : (frm.doc.monthly_gross || frm.doc.base_salary);
    if (!(Number(amount) > 0)) { box.html('<p>Enter a positive salary amount to see Basic, HRA, allowances, deductions and take-home.</p>'); return; }
    try {
        const {message} = await frappe.call({method:'sr_hrms.services.salary_preview.assignment_breakdown', args:{values:key}});
        if (frm.__salary_preview_key === key) box.html(full_salary_breakdown_html(message));
    } catch (error) {
        if (frm.__salary_preview_key === key) box.html('<p class="text-danger">Salary breakdown unavailable: ' + frappe.utils.escape_html(salary_preview_error(error)) + '</p><p>Correct the inputs or effective salary rules above. No salary data has been changed.</p>');
    }
}
const salary_preview_events = {};
for (const name of ['esi_cost_mode','pf_cost_mode','pf_share_method','pf_share_base','pf_other_allowance_component','pf_share_rate','pf_share_fixed_total','pf_share_wage_limit','pf_share_contribution_limit']) {
    salary_preview_events[name] = async frm => {
        if (name === 'pf_share_method' && !frm._applying_pf_company_default) frm._pf_company_default_checked = true;
        if (name === 'pf_cost_mode' && ['Both shares from salary','Employer share paid extra'].includes(frm.doc.pf_cost_mode)) await frm.set_value('pf_override_method','Company Rule');
        show_salary_cost_help(frm); setup_pf_override_toggle(frm); render_company_pf_summary(frm); render_full_salary_breakdown(frm);
    };
}
for (const name of ['employee','salary_structure','from_date','salary_basis','monthly_gross','annual_ctc','monthly_basic_pay','base_salary',
    'pf_override_method','pf_override_rate','pf_override_amount','pf_override_wage_limit','manage_payroll_profile',
    'payroll_esi_applicable','payroll_tds_applicable','payroll_tds_monthly_amount','tds_override_method','tds_override_amount']) {
    salary_preview_events[name] = frm => { show_salary_cost_help(frm); setup_pf_override_toggle(frm); render_full_salary_breakdown(frm); };
}
frappe.ui.form.on('Salary Structure Assignment', salary_preview_events);
frappe.ui.form.on('Salary Assignment Override', {
    override_amount: render_full_salary_breakdown,
    override_percentage: render_full_salary_breakdown,
    override_formula: render_full_salary_breakdown,
    parameters_json: render_full_salary_breakdown,
    disabled: render_full_salary_breakdown,
    salary_component: render_full_salary_breakdown,
    rule_overrides_add: render_full_salary_breakdown,
    rule_overrides_remove: render_full_salary_breakdown
});

async function load_salary_payment_defaults(frm) {
    if (!frm.doc.manage_payroll_profile || !frm.doc.employee || !frm.doc.from_date || !frm.is_new()) return;
    const key = frm.doc.employee + ':' + frm.doc.from_date;
    if (frm._payroll_defaults_key === key) return;
    frm._payroll_defaults_key = key;
    const {message} = await frappe.call({method:'sr_hrms.services.salary_setup.defaults', args:{employee:frm.doc.employee,from_date:frm.doc.from_date}});
    if (key !== frm.doc.employee + ':' + frm.doc.from_date) return;
    for (const [field,value] of Object.entries(message || {})) {
        if (frm.fields_dict['payroll_' + field]) await frm.set_value('payroll_' + field, value);
    }
    if (message?.pf_calculation_method === 'Fixed Amount' && (!frm.doc.pf_override_method || frm.doc.pf_override_method === 'Company Rule')) {
        await frm.set_value('pf_override_method', 'Fixed Employee Contribution');
        await frm.set_value('pf_override_amount', message.pf_fixed_amount);
    }
}

frappe.ui.form.on("Salary Structure Assignment", {onload(frm) { if(frm.is_new()) frm.doc.custom_sr_managed=1; }});

function salary_pf_summary_html(data, doc) {
    const esc = value => frappe.utils.escape_html(String(value ?? ''));
    if (data.has_employee_pf_component === false && data.has_employer_pf_rule === false) return '<p>No PF components in this template. PF cost-sharing settings do not create a deduction.</p>';
    if (['Both shares from salary','Employer share paid extra'].includes(doc.pf_cost_mode)) {
        const formula = doc.pf_share_method === 'Approved company rules' ?
            (data.policies || []).filter(r => ['Employee','Employer'].includes(r.side)).map(r => `${r.side}: ${r.formula || ((r.base || 'Configured base') + ' x ' + (r.rate || 0) + '%')}${Number(r.maximum) > 0 ? '; maximum monthly contribution ' + r.maximum : '; no separate contribution cap'}`).join('; ') || 'Select a salary template with approved company PF rules' : doc.pf_share_method === 'Fixed total amount' ?
            `Total monthly PF ${doc.pf_share_fixed_total || 0}, split equally between employee and employer` :
            `${doc.pf_share_base || 'Choose a PF wage base'} x ${doc.pf_share_rate || 0}% for each share${Number(doc.pf_share_wage_limit) ? '; wage ceiling ' + doc.pf_share_wage_limit : ''}`;
        return `<div class="sr-salary-pf-summary"><h5>PF cost sharing</h5><p>${esc(formula)}</p>${doc.pf_share_method !== 'Approved company rules' ? '<p>Direct shares replace company formulas and caps. Assignment maximum per share: ' + esc(doc.pf_share_contribution_limit || 'No maximum') + '.</p>' : ''}<strong>${esc(doc.pf_cost_mode)}</strong><p>${doc.pf_cost_mode === 'Both shares from salary' ? 'Employee PF plus employer PF cost recovery reduce take-home. Company pays no extra PF above the agreed amount.' : 'Only employee PF reduces take-home. Employer PF is paid in addition by the company.'}</p><p>Both shares are prorated using attendance. See the full salary breakdown below.</p>${data.has_payroll_profile === false ? '<p class="sr-pf-notice">Payroll profile missing: enable Save payment and deduction settings with this salary before saving.</p>' : ''}</div>`;
    }
    const method = doc.pf_override_method || 'Company Rule';
    const off = method === 'Not Applicable';
    const rules = data.policies || [];
    const formula = r => r.method === 'Fixed Amount' ? `Fixed monthly amount: ${r.fixed || 0}` :
        r.method === 'Formula' ? r.formula : r.method === 'Slab Based' ? 'As per configured slabs' :
        `${r.base || 'Configured salary base'} x ${r.rate || 0}%`;
    const employeeRules = rules.filter(r => r.side === 'Employee');
    const legacy = method === 'Company Rule' && !employeeRules.some(r => r.configured);
    let employee = off ? 'No employee PF deduction' : method === 'Fixed Employee Contribution' ?
        `Fixed monthly amount: ${doc.pf_override_amount || 0}` : method.startsWith('Percentage of ') ?
        `${method.replace('Percentage of ', '')} x ${doc.pf_override_rate || 0}%` :
        legacy ? 'Legacy preset: (Basic + HRA) x 12%' : employeeRules.map(formula).join('; ');
    if (!off && ['Percentage of Basic', 'Percentage of Gross'].includes(method) && Number(doc.pf_override_wage_limit)) {
        employee += `; wage base limited to ${doc.pf_override_wage_limit}`;
    }
    const employerRules = rules.filter(r => r.side === 'Employer');
    const employer = off ? 'Not applicable' : employerRules.length ? employerRules.map(formula).join('; ') : 'No employer PF rule linked';
    const notices = [];
    if (legacy && !off) {
        notices.push('Legacy employee PF uses Basic + HRA, not the formula shown in the linked rule. Existing amounts are preserved. To use another base, activate a dated Configurable Company PF Policy or explicitly select Approved company rules under PF cost sharing.');
        const caps = employeeRules.filter(r => Number(r.maximum) > 0).map(r => r.maximum);
        if (caps.length) employee += '; monthly cap ' + caps.join(' / ');
    }
    if (data.has_payroll_profile === false) notices.push(doc.manage_payroll_profile ?
        'Payment and deduction settings will be saved with this salary.' :
        'Payroll profile missing. Enable Save payment and deduction settings with this salary, then save.');
    if (!off && data.has_employee_pf_component === false) notices.push('Add an Employee PF deduction component to the selected salary structure.');
    const details = rules.map(r => `<li><strong>${esc(r.side)}: ${esc(r.name)}</strong><br>${esc(formula(r))}; proration: ${esc(r.proration || 'None')}; effective from ${esc(r.effective_from || '-')}</li>`).join('');
    return `<div class="sr-salary-pf-summary"><h5>PF breakdown</h5><div class="sr-pf-line"><span>Employee contribution</span><strong>${esc(employee)}</strong><small>Deducted from gross salary</small></div><div class="sr-pf-line"><span>Employer contribution</span><strong>${esc(employer)}</strong><small>Part of CTC; not an employee deduction</small></div>${notices.map(note => `<p class="sr-pf-notice">${esc(note)}</p>`).join('')}<details><summary>Rule details</summary><p>${esc(data.employee_source)}</p>${details ? `<ul>${details}</ul>` : '<p>No approved PF rule is linked to this structure.</p>'}</details></div>`;
}

async function render_company_pf_summary(frm) {
    const field = frm.fields_dict?.company_pf_summary;
    if (!field) return;
    const {employee, salary_structure, from_date, pf_override_method} = frm.doc;
    const key = JSON.stringify([employee, salary_structure, from_date, pf_override_method,
        frm.doc.esi_cost_mode, frm.doc.pf_override_rate, frm.doc.pf_override_amount, frm.doc.pf_override_wage_limit, frm.doc.manage_payroll_profile, frm.doc.pf_cost_mode, frm.doc.pf_share_method, frm.doc.pf_share_base, frm.doc.pf_other_allowance_component, frm.doc.pf_share_rate, frm.doc.pf_share_fixed_total, frm.doc.pf_share_wage_limit, frm.doc.pf_share_contribution_limit]);
    frm._company_pf_preview_key = key;
    if (!employee || !salary_structure || !from_date) { field.$wrapper.empty(); frm.fields_dict?.statutory_configuration?.$wrapper?.html('<p>Select employee, salary template and start date to inspect PF and ESIC configuration.</p>'); return; }
    try {
        const {message: data} = await frappe.call({method:'sr_hrms.services.company_pf.policy_summary',
            args:{employee, salary_structure, on_date:from_date, method:pf_override_method || 'Company Rule'}});
        if (frm._company_pf_preview_key !== key) return;
        frm.fields_dict?.statutory_configuration?.$wrapper?.html(statutory_configuration_html(data, frm.doc));
        if (frm.is_new() && data.pf_cost_sharing_default === 'Approved company rules' && !frm._pf_company_default_checked && (!frm.doc.pf_share_method || frm.doc.pf_share_method === 'Percentage')) {
            const pf = (data.policies || []).filter(r => ['Employee','Employer'].includes(r.side));
            if (pf.some(r => r.side === 'Employee') && pf.some(r => r.side === 'Employer')) {
                frm._pf_company_default_checked = true;
                frm._applying_pf_company_default = true;
                try { await frm.set_value('pf_share_method', 'Approved company rules'); }
                finally { frm._applying_pf_company_default = false; }
                return render_company_pf_summary(frm);
            }
        }
        field.$wrapper.html(salary_pf_summary_html(data, frm.doc));
        if (frm.is_new() && data.legacy_pf && frm.doc.pf_cost_mode !== 'Use existing setup') {
            const notice = $('<div class="alert alert-warning">').text(
                __('This template already calculates PF. Keep its existing formula or choose a template with approved employee and employer PF rules.')
            );
            $('<button type="button" class="btn btn-default btn-sm ml-2">')
                .text(__('Keep existing PF setup')).on('click', async () => {
                    if (frm.doc.salary_structure !== salary_structure || !frm.is_new()) return;
                    await frm.set_value('pf_cost_mode', 'Use existing setup');
                    await render_company_pf_summary(frm);
                }).appendTo(notice);
            field.$wrapper.prepend(notice);
        }
    } catch (error) {
        if (frm._company_pf_preview_key === key) {
            const message = '<div class="text-danger">PF/ESIC configuration unavailable: ' + frappe.utils.escape_html(salary_preview_error(error)) + '</div>';
            field.$wrapper.html(message);
            frm.fields_dict?.statutory_configuration?.$wrapper?.html(message);
        }
    }
}
frappe.ui.form.on('Salary Structure Assignment', {
    employee: render_company_pf_summary,
    salary_structure: render_company_pf_summary, from_date: render_company_pf_summary,
    pf_override_method: render_company_pf_summary, pf_override_rate: render_company_pf_summary,
    pf_override_amount: render_company_pf_summary, pf_override_wage_limit: render_company_pf_summary,
    manage_payroll_profile: render_company_pf_summary
});
