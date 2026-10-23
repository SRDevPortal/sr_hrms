frappe.ui.form.handlers['Salary Structure'] = {};
frappe.ui.form.on('Salary Structure', {
    onload(frm) { if (frm.is_new()) frm.doc.custom_sr_managed = 1; },
    refresh(frm) {
        sr_hrms.setup_salary_detail_grid(frm);
        render_salary_breakdown(frm);
    }
});

async function render_salary_breakdown(frm) {
    const field = frm.fields_dict.earnings;
    if (!field) return;
    let box = field.$wrapper.children('.salary-breakdown');
    if (!box.length) box = $('<div class="salary-breakdown"></div>').prependTo(field.$wrapper);
    const escape = frappe.utils.escape_html;
    const titles = {};
    await Promise.all([...new Set((frm.doc.earnings || []).map(row => row.salary_component).filter(Boolean))].map(async name => {
        const result = await frappe.db.get_value('Salary Component', name, 'salary_component');
        titles[name] = result.message?.salary_component || name;
    }));
    const rows = (frm.doc.earnings || []).map(row => {
        const formula = (row.formula || '').trim();
        const match = formula.match(/^base_salary\s*\*\s*(\d+(?:\.\d+)?)$/);
        let calculation;
        if (row.rule_mode === 'Approved Payroll Rule') {
            calculation = __('Calculated by payroll rule');
        } else if (match) {
            calculation = `${Number((Number(match[1]) * 100).toFixed(6))}% ${__('of monthly gross')}`;
        } else {
            calculation = formula || `${__('Fixed amount')}: ${format_currency(row.amount || 0, frm.doc.currency)}`;
        }
        return `<tr><td>${escape(titles[row.salary_component] || row.salary_component || '')}</td><td>${escape(calculation)}</td></tr>`;
    }).join('');
    box.html(`<h5>${__('Salary breakdown')}</h5><table class="table table-bordered"><thead><tr><th>${__('Component')}</th><th>${__('Calculation')}</th></tr></thead><tbody>${rows}</tbody></table><p class="text-muted">${__('Percentages apply to each employee’s assigned monthly gross. Actual pay can vary with payable days and approved benefits.')}</p>`);
}

frappe.ui.form.on('Salary Detail', {
    formula: render_salary_breakdown,
    amount: render_salary_breakdown,
    salary_component: render_salary_breakdown,
    rule_mode: render_salary_breakdown,
    earnings_add: render_salary_breakdown,
    earnings_remove: render_salary_breakdown
});
