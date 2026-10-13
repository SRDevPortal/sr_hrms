frappe.ui.form.on("Employee Company Transfer HRO", {
  setup(frm) {
    frm.set_query("destination_company", () => ({
      query: "sr_hrms.sr_hrms.doctype.employee_company_transfer_hro.employee_company_transfer_hro.get_destination_companies",
      filters: { source_company: frm.doc.source_company },
    }));
    const destinationLinks = {
      new_department: "Department HRO",
      new_designation: "Designation HRO",
      new_work_location: "Work Location HRO",
      new_employee_grade: "Employee Grade HRO",
      new_employment_type: "Employment Type HRO",
    };
    Object.keys(destinationLinks).forEach((fieldname) => {
      frm.set_query(fieldname, () => ({ filters: { company: frm.doc.destination_company, disabled: 0 } }));
    });
    frm.set_query("new_reports_to", () => ({
      filters: { company: frm.doc.destination_company, status: ["!=", "Exited"] },
    }));
  },

  refresh(frm) {
    if (frm.is_new() || !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))) return;

    if (frm.doc.status === "Draft") {
      frm.add_custom_button(__("Submit for Destination Approval"), () => {
        return sr_hrms.run_request_action(frm, "submit_for_destination_approval");
      });
    }
    if (frm.doc.status === "Pending Destination Approval") {
      frm.add_custom_button(__("Approve Destination"), () => {
        return sr_hrms.run_request_action(frm, "approve_destination");
      });
      frm.add_custom_button(__("Reject"), () => {
        frappe.prompt(
          [{ fieldname: "reason", fieldtype: "Small Text", label: __("Rejection Reason"), reqd: 1 }],
          (values) => sr_hrms.run_request_action(frm, "reject", { reason: values.reason }),
          __("Reject Transfer")
        );
      });
    }
    if (frm.doc.status === "Execution Failed") {
      frm.add_custom_button(__("Retry Execution"), () => {
        return sr_hrms.run_request_action(frm, "retry_execution");
      });
    }
  },
});
