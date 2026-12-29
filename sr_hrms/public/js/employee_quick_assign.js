frappe.provide('sr_hrms');
sr_hrms.assign_from_profile = function (data, item, current, load) {
  const esc = (v) => frappe.utils.escape_html(String(v ?? ''));
  const date = (v) => frappe.datetime.str_to_user(String(v).slice(0, 10));
  async function assign(check) {
    const snapshot = data,
      employee = snapshot.employee.name,
      kind = check.doctype,
      day = snapshot.as_of;
    if (kind === 'Leave Allocation') {
      const policy = data.checks.find((r) => r.doctype === 'Leave Policy Assignment');
      if (policy?.can_assign) {
        return frappe.confirm(
          __('Assign a leave policy first? You can then allocate days from this profile.'),
          () => {
            if (current()) assign(policy);
          }
        );
      }
    }
    const args = { employee, kind, day };
    const api = 'sr_hrms.services.employee_360.';
    const payroll = kind === 'Employee Payroll Profile',
      allocation = kind === 'Leave Allocation';
    const list = payroll ? [] : (await frappe.call({ method: api + 'choices', args, type: 'GET' })).message;
    if (!current()) return;
    if (allocation && !list.length) {
      await load();
      return frappe.show_alert({message: __('No manual allocation due. Check current balances and accruals.'), indicator: 'blue'});
    }
    if (!payroll && !list.length)
      return frappe.msgprint(__('No eligible options found. Check company setup and access.'));
    const fields = [];
    const field = (fieldname, label, fieldtype, options, extra = {}) =>
      fields.push({ fieldname, label, fieldtype, options, ...extra });
    const choose = (key, label, options) => field(key, label, 'Select', ['', ...options], { reqd: 1 });
    field(
      'person',
      'Employee',
      'HTML',
      `<b>${esc(snapshot.employee.employee_name)}</b> · ${esc(
        employee
      )}<p class="text-muted">Effective on ${esc(date(day))}. Existing assignments will not be replaced.</p>`
    );
    if (!payroll) {
      const opts = list.map((x) => ({ label: x.label, value: x.value }));
      field(
        'master',
        allocation ? 'Leave type' : kind === 'Salary Structure Assignment' ? 'Salary structure' : check.label,
        'Select',
        [{ value: '', label: 'Select…' }, ...opts],
        { reqd: 1, default: list.length === 1 ? list[0].value : '' }
      );
    }
    if (allocation) field('days', 'Paid leave days', 'Float', null, { reqd: 1 });
    if (kind === 'Salary Structure Assignment') {
      choose('basis', 'Salary basis', ['Monthly Gross', 'Annual CTC']);
      field('amount', 'Amount for selected basis', 'Currency', null, {
        reqd: 1,
        description: 'Uses existing PF and ESIC cost settings. Payroll profile is assigned separately.',
      });
    }
    if (payroll) {
      choose('payment_mode', 'Payment mode', ['Bank Transfer', 'Cheque', 'Cash']);
      choose('pf_method', 'Employee PF', ['Off', 'Percentage', 'Fixed Amount']);
      field('pf_amount', 'PF rate (%) or fixed monthly amount', 'Float', null, {
        depends_on: 'eval:doc.pf_method && doc.pf_method!="Off"',
      });
      field('pf_limit', 'PF wage ceiling (optional)', 'Currency', null, {
        depends_on: 'eval:doc.pf_method=="Percentage"',
      });
      field('tds', 'Monthly TDS', 'Currency');
      field('esi', 'ESIC applicable', 'Check');
    }
    field('dates', '', 'Section Break');
    const first = day.slice(0, 7) + '-01',
      joined = snapshot.employee.date_of_joining;
    field('start', 'Effective from', 'Date', null, {
      reqd: 1,
      default: joined && joined > first ? joined : first,
    });
    field('col', '', 'Column Break');
    const until = snapshot.employee.relieving_date;
    field('end', 'Valid through', 'Date', null, {
      reqd: allocation ? 1 : 0,
      default: allocation
        ? [
            frappe.datetime.add_days(frappe.datetime.add_months(first, 1), -1),
            until || '9999-12-31',
          ].sort()[0]
        : until || '',
      description: allocation ? 'Required for allocation' : 'Blank means ongoing',
    });
    const dlg = new frappe.ui.Dialog({
      title: 'Assign ' + check.label.toLowerCase(),
      fields,
      primary_action_label: 'Save assignment',
      async primary_action(values) {
        if (!current()) {
          dlg.hide();
          return;
        }
        if (dlg.saving) return;
        dlg.saving = true;
        dlg.get_primary_btn().prop('disabled', true);
        try {
          await frappe.call({
            method: api + 'assign',
            type: 'POST',
            args: { ...args, values: JSON.stringify(values) },
            freeze: true,
          });
          dlg.hide();
          frappe.show_alert({ message: __(check.label + ' assigned'), indicator: 'green' });
          if (current()) await load();
        } finally {
          dlg.saving = false;
          dlg.get_primary_btn().prop('disabled', false);
        }
      },
    });
    dlg.show();
  }
  return assign(item);
};
