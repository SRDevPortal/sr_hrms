// Employee HRO select access must not be expanded into access to private HR HRO fields.
for (const doctype of ["Salary Structure Assignment", "Additional Salary", "Employee Payroll Profile", "Salary Slip", "Payroll Tax Declaration"]) {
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
      if (["Additional Salary", "Employee Payroll Profile"].includes(frm.doctype)) {
        values.currency = message.currency;
      }
      if (frm.fields_dict.employee_name) values.employee_name = message.employee_name;
      await frm.set_value(values);
    }
  };
  frappe.ui.form.on(doctype, { employee: populate, onload: (frm) => frm.doc.employee && populate(frm) });
}
