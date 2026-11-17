frappe.ui.form.on("Work Schedule Assignment", {
  setup(frm) {
    frm.set_query("employee", () => ({
      query: "sr_hrms.api.employee_search.search",
    }));
    frm.set_df_property("employee", "description",
      __("Search by employee name or employee ID. Results include employees without a login; type to find employees beyond the initial suggestions."));
    frm.set_query("work_schedule", () => ({
      filters: { company: frm.doc.company, disabled: 0 },
    }));
  },
});
