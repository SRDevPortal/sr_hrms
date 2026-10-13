// Employee HRO select access must not be expanded into access to private HR HRO fields.
for (const doctype of ["Salary Structure Assignment HRO", "Payroll Variable Input HRO", "Employee Payroll Profile HRO", "Salary Slip HRO", "Payroll Tax Declaration HRO"]) {
  const populate = async (frm) => {
    if (!frm.is_new()) return;
    const employee = frm.doc.employee;
    if (!employee) {
      await frm.set_value({ employee_name: "", company: "" });
      return;
    }
    const { message } = await frappe.call({
      method: "sr_hrms.services.payroll.get_payroll_employee_identity",
      args: { employee },
    });
    if (frm.doc.employee === employee) {
      const values = { company: message.company };
      if (["Payroll Variable Input HRO", "Employee Payroll Profile HRO"].includes(frm.doctype)) {
        values.currency = message.currency;
      }
      if (frm.fields_dict.employee_name) values.employee_name = message.employee_name;
      await frm.set_value(values);
    }
  };
  frappe.ui.form.on(doctype, { employee: populate, onload: (frm) => frm.doc.employee && populate(frm) });
}
