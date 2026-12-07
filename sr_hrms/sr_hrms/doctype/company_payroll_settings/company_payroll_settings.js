frappe.ui.form.on("Company Payroll Settings", {
	refresh(frm) {
		if (frm.is_new()) return;
		const can_manage_payroll = frappe.session.user === "Administrator"
			|| (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))
			|| frappe.user.has_role("Accounts Manager HRO");
		if (can_manage_payroll) {
			frm.add_custom_button(__("Create India Payroll Template"), () => {
				frappe.call({
					method: "sr_hrms.setup.india_payroll.create_india_payroll_template",
					args: {company: frm.doc.company},
					freeze: true,
					freeze_message: __("Creating draft payroll rules..."),
				}).then((response) => frappe.msgprint(__("Created {0} draft rules and salary structure {1}.", [response.message.rules.length, response.message.salary_structure])));
			});
		}
	}
});

// PF settings are governed by effective-dated Payroll Rules, independently per side.
frappe.ui.form.on('Company Payroll Settings', {
    refresh(frm) {
        if (!frm.doc.company || frm.is_new()) return;
        const allowed = frappe.session.user === 'Administrator' ||
            ['HR HRO','Admin HRO','HR Manager HRO','Accounts Manager HRO'].some(r => frappe.user.has_role(r));
        if (!allowed) return;
        frm.add_custom_button(__('View PF Policies'), () => {
            frappe.route_options = {company: frm.doc.company, pf_configurable_policy: 1};
            frappe.set_route('List', 'Payroll Rule');
        }, __('PF Configuration'));
        frm.add_custom_button(__('View ESIC Policies'), () => {
            frappe.route_options = {company: frm.doc.company, template_code: ['in', ['ESI_EMPLOYEE', 'ESI_EMPLOYER']]};
            frappe.set_route('List', 'Payroll Rule');
        }, __('ESIC Configuration'));
        frm.add_custom_button(__('View Salary Templates'), () => {
            frappe.route_options = {company: frm.doc.company};
            frappe.set_route('List', 'Salary Structure');
        });
        for (const side of ['Employee','Employer']) {
            frm.add_custom_button(__('Create {0} PF Policy', [side]), () => frappe.new_doc('Payroll Rule', {
                company: frm.doc.company, template_code: side === 'Employee' ? 'EPF_EMPLOYEE' : 'EPF_EMPLOYER',
                rule_name: side + ' PF Policy', category: side === 'Employee' ? 'Employee Deduction' : 'Employer Contribution',
                pf_configurable_policy: 1, pf_wage_base: side === 'Employee' ? 'basic + hra' : 'basic',
                calculation_method: 'Percentage', calculation_base: side === 'Employee' ? 'basic + hra' : 'basic',
                percentage: 12, proration_method: 'Attendance', result_period: 'Monthly',
                affects_gross: 0, affects_net_pay: side === 'Employee' ? 1 : 0,
                affects_ctc: side === 'Employer' ? 1 : 0, affects_taxable_income: 0
            }), __('PF Configuration'));
        }
    }
});
