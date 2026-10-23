frappe.ui.form.handlers["Employee Separation"] = {};
frappe.ui.form.on("Employee Separation", {
    setup(frm) {
        frm.set_df_property("last_working_date", "reqd", 1);
        frm.set_df_property("reason", "reqd", 1);
        frm.set_query("salary_slip", () => ({filters: {employee: frm.doc.employee, company: frm.doc.company, status: "Submitted"}}));
    },
    last_working_date: sync_exit_date,
    validate: sync_exit_date,
    refresh(frm) {
        const manager = frappe.session.user === "Administrator" || frappe.user_roles.some(role => ["HR HRO", "Admin HRO", "HR Manager HRO", "Accounts Manager HRO"].includes(role));
        if (!manager || frm.is_new()) return;
        const call = async (method, args = {}) => {
            if (frm.is_dirty()) {frappe.msgprint(__("Save your changes first.")); return;}
            await frm.call({method, doc: frm.doc, args, freeze: true});
            await frm.reload_doc();
        };
        if (frm.doc.status === "Draft") {
            if (frappe.session.user === "Administrator" || (frappe.user_roles.includes("HR HRO") || frappe.user_roles.includes("Admin HRO") || frappe.user_roles.includes("HR Manager HRO"))) frm.add_custom_button(__("Start clearance"), () => call("start_clearance"));
            frm.add_custom_button(__("Cancel draft"), () => call("cancel_exit"));
        }
        if (frm.doc.status === "Clearance In Progress") frm.add_custom_button(__("Confirm clearance complete"), () => call("finish_clearance"));
        if (frm.doc.status === "Cleared") frm.add_custom_button(__("Approve settlement"), () => call("approve_settlement"));
        if (frm.doc.status === "Settlement Approved") {
            frm.add_custom_button(__("Withdraw approval"), () => call("withdraw_approval"));
            frm.add_custom_button(__("Record payment and complete exit"), () => frappe.prompt([
                {fieldname: "payment_reference", label: __("Payment / Recovery Reference"), fieldtype: "Data", reqd: 1},
                {fieldname: "payment_date", label: __("Payment / Recovery Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1}
            ], values => call("complete_exit", values), __("Confirm payment or recovery already completed")));
        }
        const guidance = {
            Draft: "Confirm the last working date, then start clearance. Starting clearance updates the Employee HRO's last working date.",
            "Clearance In Progress": "Complete and save the checklist, then confirm clearance. Add any extra tasks your company requires.",
            Cleared: "Link the submitted final-month salary slip. Add reviewed earnings and deductions with calculation evidence, then ask a different manager to approve.",
            "Settlement Approved": "Complete the actual payment or recovery outside SR HRMS, then record its reference to close the exit.",
            Completed: "Exit completed. The employee is marked Exited and the settlement is locked."
        };
        frm.set_intro(__(guidance[frm.doc.status] || "This exit draft was cancelled."), "blue");
    }
});

frappe.ui.form.on("Employee Separation", {onload(frm) {
    if(frm.is_new()) {
        frm.doc.custom_sr_managed=1;
        return sync_exit_date(frm);
    }
}});

function sync_exit_date(frm) {
    return frm.set_value("boarding_begins_on", frm.doc.last_working_date || null);
}
