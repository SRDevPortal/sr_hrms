frappe.ui.form.on("Salary Component", {
    setup(frm) {
        frm.set_df_property("component_name", "reqd", 1);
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
