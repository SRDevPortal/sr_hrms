frappe.ui.form.on("Leave Policy HRO", {
    refresh(frm) {
        const yearly = (frm.doc.leave_policy_details || []).reduce((total, row) => total + flt(row.annual_allocation), 0);
        frm.set_intro(frm.doc.enable_monthly_accrual
            ? __("Yearly entitlement: {0} days. Monthly credits release this same entitlement after completed months. Unused leave stays in the balance and the next credit is added to it; used leave is deducted.", [yearly])
            : __("Yearly entitlement: {0} days. Automatic monthly credits are off.", [yearly]), "blue");
        if (!frm.is_new() && frm.doc.enable_monthly_accrual && ((frappe.user_roles.includes("HR HRO") || frappe.user_roles.includes("Admin HRO") || frappe.user_roles.includes("HR Manager HRO")) || frappe.session.user === "Administrator")) {
            frm.add_custom_button(__("Credit completed months"), async () => {
                if (frm.is_dirty()) { frappe.msgprint(__("Save the policy first.")); return; }
                const result = await frm.call({method: "credit_monthly_leave", doc: frm.doc, freeze: true});
                frappe.msgprint(__("Credited {0} days across {1} allocation-months.", [result.message.days_credited, result.message.months_posted]));
            });
        }
    }
});

frappe.ui.form.on("Leave Policy Detail HRO", {
    annual_allocation(frm, cdt, cdn) { update_monthly_rate(cdt, cdn); },
    monthly_credit_from_annual(frm, cdt, cdn) { update_monthly_rate(cdt, cdn); }
});

function update_monthly_rate(cdt, cdn) {
    const row = locals[cdt][cdn];
    if (row.monthly_credit_from_annual) {
        frappe.model.set_value(cdt, cdn, "monthly_earned_leave", flt(row.annual_allocation / 12, 6));
    }
}
