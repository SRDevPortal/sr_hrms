frappe.ui.form.on("Payroll Rule", {
	refresh(frm) {
		if (frm.is_new()) return;
		const can_manage = frappe.session.user === 'Administrator' || (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO")) || frappe.user.has_role("Accounts Manager HRO");
		if (!can_manage) return;
		if (["Draft", "Rejected", "Pending Approval"].includes(frm.doc.status)) {
			frm.set_intro(__("Save your changes, then activate this rule. No separate approval is required."));
			if (!frm.is_dirty()) frm.add_custom_button(__("Activate Rule"), () => sr_hrms.run_request_action(frm, "activate"));
		}
		if (frm.doc.status === "Approved") {
			frm.add_custom_button(__("Retire"), () => sr_hrms.run_request_action(frm, "retire"));
		}
	}
});

frappe.ui.form.on('Payroll Rule', {
    pf_configurable_policy(frm) {
        if (!frm.doc.pf_configurable_policy) return;
        frappe.msgprint(__('Configure base/formula, percentage or amount, caps, proration and rounding. After activation, link this component as an Approved Payroll Rule in the salary structure. Employee-specific PF choices take priority over the Company Rule.'));
    }
});

// Keep incomplete drafts editable; show the same activation requirement next to the field.
function sr_esi_rule_hint(frm) {
    if (!['ESI_EMPLOYEE','ESI_EMPLOYER'].includes(frm.doc.template_code)) return;
    frm.set_df_property('condition_expression', 'description',
        'Required before activation unless the formula already contains an explicit wage eligibility condition. Use esi_eligibility_wages and the company-approved limit.');
}
frappe.ui.form.on('Payroll Rule', {refresh: sr_esi_rule_hint, template_code: sr_esi_rule_hint});

async function sr_esi_editor(frm) {
    const label = __('ESIC base and rate');
    frm.remove_custom_button(label);
    const doc = frm.doc;
    if (!doc.company || !['ESI_EMPLOYEE','ESI_EMPLOYER'].includes(doc.template_code) ||
        (!frm.is_new() && doc.status !== 'Draft')) return;
    const owner = doc.company;
    const options = await frappe.xcall('sr_hrms.services.company_workflows.editor_options', {owner});
    if (!options?.esi || frm.doc !== doc || doc.company !== owner) return;
    frm.add_custom_button(label, () => {
        const dialog = new frappe.ui.Dialog({
            title: label,
            fields: [
                {fieldtype:'Select', fieldname:'base', label:__('Contribution base'),
                    options:'Monthly gross\nMonthly CTC\nBasic + Other allowance', reqd:1},
                {fieldtype:'Data', fieldname:'abbr', label:__('Other allowance abbreviation'),
                    depends_on:"eval:doc.base=='Basic + Other allowance'"},
                {fieldtype:'Float', fieldname:'rate', label:__('Rate (%)'), precision:5, reqd:1},
                {fieldtype:'Small Text', fieldname:'condition', label:__('Eligibility condition'),
                    default:doc.condition_expression || '', reqd:1,
                    description:__('Use the approved wage and CTC conditions. Cost recovery is set on the assignment.')},
            ],
            primary_action_label: __('Apply to draft'),
            async primary_action(v) {
                if (frm.doc !== doc || doc.company !== owner || (!frm.is_new() && doc.status !== 'Draft'))
                    frappe.throw(__('Reopen the draft first.'));
                const other = (v.abbr || '').trim().toLowerCase();
                if (!(v.rate > 0 && v.rate <= 100)) frappe.throw(__('Enter a rate above zero and up to 100%.'));
                if (v.base === 'Basic + Other allowance' && !/^[a-z][a-z0-9_]*$/.test(other))
                    frappe.throw(__('Enter a valid earnings component abbreviation.'));
                const base = v.base === 'Monthly gross' ? 'monthly_gross' :
                    v.base === 'Monthly CTC' ? '(annual_ctc / 12)' : '(basic + ' + other + ')';
                await frm.set_value({calculation_method:'Formula', formula:base + ' * ' + v.rate + ' / 100',
                    condition_expression:v.condition.trim()});
                dialog.hide();
            },
        });
        dialog.show();
    });
}
frappe.ui.form.on('Payroll Rule', {refresh:sr_esi_editor, company:sr_esi_editor, template_code:sr_esi_editor});
