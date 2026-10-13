frappe.listview_settings['Leave Accrual HRO'] = {
  hide_name_column: true,
  add_fields: ['employee_name', 'leave_type_name', 'earned_month', 'credited_days'],
  refresh(listview) {
    listview.page.set_title(__('Monthly Leave Credits'));
    listview.page.clear_primary_action();
  },
  onload(listview) {
    listview.page.add_inner_button(__('View Leave Balances'), () => frappe.set_route('query-report', 'Employee Leave Balance HRO'));
  },
};
