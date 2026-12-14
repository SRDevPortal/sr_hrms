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
