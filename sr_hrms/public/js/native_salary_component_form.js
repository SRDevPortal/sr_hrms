frappe.ui.form.on("Salary Component", {
    setup(frm) {
        frm.set_df_property("component_name", "reqd", 1);
    },
    refresh(frm) {
        const mapped = (frm.doc.accounts || []).some(row =>
            row.account && row.company === frm.doc.company);
        frm.set_intro(frm.doc.company && !frm.doc.statistical_component && !mapped
            ? __("Accounting account mapping is pending for this company. Complete it before posting payroll to accounting.")
            : "", "orange");
    },
    component_name: sync_salary_component_identity,
    abbr: sync_salary_component_identity,
    validate: sync_salary_component_identity,
});

function sync_salary_component_identity(frm) {
    const name = (frm.doc.component_name || "").trim();
    const abbreviation = (frm.doc.abbr || "").trim().toUpperCase()
        || name.split(/\s+/).filter(Boolean).map(word => word[0]).join("").toUpperCase();
    // Populate native mandatory fields before browser validation; the server
    // retains its normal abbreviation uniqueness checks.
    return frm.set_value({salary_component: name, salary_component_abbr: abbreviation});
}
