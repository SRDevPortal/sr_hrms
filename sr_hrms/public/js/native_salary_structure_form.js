frappe.ui.form.handlers['Salary Structure'] = {};
frappe.ui.form.on('Salary Structure', {
    onload(frm) { if (frm.is_new()) frm.doc.custom_sr_managed = 1; },
    refresh(frm) {
        sr_hrms.setup_salary_detail_grid(frm);
        render_salary_breakdown(frm);
    }
});

function salary_rule_formula_cell(value, df, options, row, details) {
    const escape = frappe.utils.escape_html;
    if (row?.rule_mode !== 'Approved Payroll Rule') return escape(String(value || ''));
    const rule = (details || []).find(item => item.component === row.salary_component);
    if (!rule) return `<span class="text-muted">${__('Approved rule: see breakdown')}</span>`;
    return `<span class="sr-rule-formula" title="${escape(__('From the approved payroll rule; edit the linked rule below'))}">${escape(rule.calculation)}</span>`;
}

function show_salary_rule_formulas(frm, details) {
    frm.__salary_rule_details = details;
    for (const name of ['earnings', 'deductions']) {
        const grid = frm.fields_dict[name]?.grid;
        if (!grid) continue;
        grid.update_docfield_property('formula', 'formatter', (value, df, options, row) =>
            salary_rule_formula_cell(value, df, options, row, details));
        grid.update_docfield_property('formula', 'read_only_depends_on', "eval:doc.rule_mode == 'Approved Payroll Rule'");
        grid.reset_grid();
    }
}

function show_salary_rule_editor(frm, cdt, cdn) {
    if (frm.doctype !== 'Salary Structure') return;
    const row = locals[cdt]?.[cdn];
    const editor = frm.fields_dict[row?.parentfield]?.grid?.grid_rows_by_docname[cdn]?.grid_form;
    if (!editor) return;
    editor.wrapper.find('.sr-approved-rule-editor').remove();
    const approved = row.rule_mode === 'Approved Payroll Rule';
    editor.fields_dict.formula?.$wrapper.toggle(!approved);
    editor.fields_dict.amount?.$wrapper.toggle(!approved);
    if (!approved) return;
    const info = (frm.__salary_rule_details || []).find(item => item.component === row.salary_component);
    const esc = frappe.utils.escape_html;
    $('<div class="sr-approved-rule-editor alert alert-info"></div>').html(info ?
        `<strong>Effective formula</strong><p><code>${esc(info.calculation)}</code></p><a class="btn btn-default btn-sm" href="/app/payroll-rule/${encodeURIComponent(info.rule)}">Open PF / payroll rule</a><p>This formula comes from the approved company rule. Approved rules cannot be overwritten: create a new version with the required effective date, then activate it. Changes apply to employees using that rule. For one employee, use the salary assignment override.</p>` :
        'Save the template and check the effective approved rule to load its formula.').prependTo(editor.form_area);
}

async function render_salary_breakdown(frm) {
    const field = frm.fields_dict.deductions;
    if (!field) return;
    // The native layout leaves deductions in a half-width column. Give its
    // component/formula grid the same readable width as earnings.
    field.$wrapper.closest('.form-column').css({width: '100%', maxWidth: '100%', flex: '1 0 100%'});
    field.$wrapper.closest('.section-body').css('flex-wrap', 'wrap');
    const request = (frm.__salary_breakdown_request || 0) + 1;
    frm.__salary_breakdown_request = request;
    let box = field.$wrapper.children('.salary-breakdown');
    if (!box.length) box = $('<div class="salary-breakdown"></div>').appendTo(field.$wrapper);
    const escape = frappe.utils.escape_html;
    const titles = {};
    show_salary_rule_formulas(frm, []);
    let ruleDetails = [];
    frm.set_df_property('earnings', 'label', 'Earning and employer contribution rules');
    frm.set_df_property('earnings_section', 'label', 'Template component editor');
    if (!frm.is_new()) {
        try {
            const result = await frappe.call({method:'sr_hrms.services.salary_preview.structure_details', args:{salary_structure:frm.doc.name}});
            ruleDetails = result.message || [];
        } catch (error) {
            if (request === frm.__salary_breakdown_request) box.html('<p class="text-danger">Effective payroll rule details could not be loaded. Check approved rule dates.</p>');
            return;
        }
    }
    const allRows = [...(frm.doc.earnings || []), ...(frm.doc.deductions || [])];
    await Promise.all([...new Set(allRows.map(row => row.salary_component).filter(Boolean))].map(async name => {
        const result = await frappe.db.get_value('Salary Component', name, 'salary_component');
        titles[name] = result.message?.salary_component || name;
    }));
    if (request !== frm.__salary_breakdown_request) return;
    show_salary_rule_formulas(frm, ruleDetails);
    frm.set_df_property('earnings', 'label', 'Earning and employer contribution rules');
    frm.set_df_property('earnings_section', 'label', 'Template component editor');
    frm.fields_dict.earnings.$wrapper.find('.control-label').first().text(__('Earning and employer contribution rules'));
    const rows = allRows.map(row => {
        const info = ruleDetails.find(r => r.component === row.salary_component);
        const category = info?.category || (row.parentfield === 'deductions' ? 'Employee Deduction' : 'Earning');
        const formula = (row.formula || '').trim();
        const match = formula.match(/^base_salary\s*\*\s*(\d+(?:\.\d+)?)$/);
        let calculation;
        if (row.rule_mode === 'Approved Payroll Rule') {
            calculation = info?.calculation || __('Save the template to load the approved formula');
        } else if (match) {
            calculation = `${Number((Number(match[1]) * 100).toFixed(6))}% ${__('of monthly gross')}`;
        } else {
            calculation = formula || `${__('Fixed amount')}: ${format_currency(row.amount || 0, frm.doc.currency)}`;
        }
        return {category, html: `<tr><td>${escape(titles[row.salary_component] || row.salary_component || '')}</td><td>${escape(calculation)}</td><td>${info?.rule ? `<a href="/app/payroll-rule/${encodeURIComponent(info.rule)}">View / edit rule</a>` : 'Template formula'}</td></tr>`};
    });
    const tables = [...new Set(rows.map(r => r.category))].map(category => `<h5>${escape(category === 'Earning' ? 'Employee earnings' : category)}</h5><div class="table-responsive"><table class="table table-bordered"><thead><tr><th>Component</th><th>Calculation</th><th>Source</th></tr></thead><tbody>${rows.filter(r => r.category === category).map(r => r.html).join('')}</tbody></table></div>`).join('');
    box.html(`<h4>Template breakdown</h4>${tables}<p class="text-muted">Employer contributions increase CTC; they are not employee earnings. Approved-rule formulas are shown here and edited through View / edit rule. The template editor's Formula field is used only for Legacy Amount / Formula rows.</p>`);
    box.append(`<details class="salary-formula-help"><summary>${__('How to enter a formula')}</summary><p><code>base_salary</code> ${__('means the assigned monthly gross, not the Basic component.')}</p><p><code>base_salary * 0.50</code> = ${__('50% of monthly gross. Use the approved percentage for each component.')}</p><p>${__('For a fixed earning, enter Monthly Amount. For a formula earning, enter Formula and leave Monthly Amount zero. Approved Payroll Rule rows use their linked approved rule.')}</p><p>${__('Employee PF is a deduction. Employer PF must use a separate Employer Contribution payroll rule; it must not be added to the employee deduction.')}</p></details>`);
}

frappe.ui.form.on('Salary Detail', {
    form_render: show_salary_rule_editor,
    formula: render_salary_breakdown,
    amount: render_salary_breakdown,
    salary_component: render_salary_breakdown,
    rule_mode: render_salary_breakdown,
    earnings_add: render_salary_breakdown,
    earnings_remove: render_salary_breakdown,
    deductions_add: render_salary_breakdown, deductions_remove: render_salary_breakdown
});
