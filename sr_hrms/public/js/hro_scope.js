frappe.provide("sr_hrms");
sr_hrms.hro_routes = {"payroll-rule": "payroll-rule", "leave-balance-adjustment": "leave-balance-adjustment", "employee-checkin": "employee-checkin", "device-sync-error": "device-sync-error", "device-sync-log": "device-sync-log", "shift-type": "shift-type", "absence-category": "absence-category", "leave-allocation": "leave-allocation", "salary-slip": "salary-slip", "leave-policy": "leave-policy", "payroll-rule-slab": "payroll-rule-slab", "comp-off-request": "holiday-work-request", "payroll-tax-declaration": "payroll-tax-declaration", "employee": "employee", "attendance-policy": "attendance-policy", "attendance-period": "attendance-period", "leave-policy-assignment": "leave-policy-assignment", "company": "company", "leave-type": "leave-type", "attendance-regularization": "attendance-regularization", "exit-clearance-task": "exit-clearance-task", "payroll-employee-detail": "payroll-employee-detail-hro", "employee-address": "sr-employee-address", "employee-exit": "employee-separation", "employee-previous-experience": "employee-previous-experience-hro", "hr-email-settings": "hr-email-settings", "designation": "designation", "company-payroll-settings": "company-payroll-settings", "employee-payroll-profile": "employee-payroll-profile", "leave-monthly-settlement": "leave-monthly-settlement", "work-schedule-day": "work-schedule-day", "employee-emergency-contact": "sr-employee-emergency-contact", "attendance": "attendance", "comp-off-ledger-entry": "comp-off-ledger-entry", "work-schedule": "work-schedule", "payroll-rule-parameter": "payroll-rule-parameter", "work-schedule-assignment": "work-schedule-assignment", "payroll-variable-input": "additional-salary", "leave-policy-detail": "leave-policy-detail-hro", "exit-settlement-item": "exit-settlement-item", "shift-assignment": "shift-assignment", "hr-message": "hr-message", "salary-assignment-override": "salary-assignment-override", "employee-profile-change-request": "employee-profile-change-request", "employee-company-history": "employee-company-history-hro", "attendance-device": "attendance-device", "employment-type": "employment-type", "employee-document": "sr-employee-document", "salary-structure-component": "salary-structure-component-hro", "hr-policy-settings": "hr-policy-settings", "attendance-processing-error": "attendance-processing-error", "people-event": "people-event", "attendance-request": "attendance-request", "leave-accrual": "leave-accrual", "leave-period": "leave-period", "salary-structure": "salary-structure", "salary-structure-assignment": "salary-structure-assignment", "payroll-entry": "payroll-entry", "attendance-processing-log": "attendance-processing-log", "work-location": "branch", "holiday": "holiday-hro", "absence-settings": "absence-settings", "employee-grade": "employee-grade", "department": "department", "employee-company-transfer": "employee-transfer", "employee-dependent": "sr-employee-dependent", "salary-component": "salary-component", "payroll-period": "payroll-cycle", "holiday-list": "holiday-list", "leave-application": "leave-application", "salary-slip-component": "salary-slip-component-hro", "leave-ledger-entry": "leave-ledger-entry", "employee-biometric-mapping": "employee-biometric-mapping", "employee-education": "employee-education-hro", "employee-leave-balance": "employee-leave-balance-hro", "payroll-readiness": "payroll-readiness-hro", "employee-attendance-summary": "employee-attendance-summary-hro", "absence": "absence-hro", "monthly-leave-closing": "monthly-leave-closing", "attendance-correction": "attendance-correction-hro", "holiday-calendar": "holiday-calendar-hro", "todays-attendance-hro": "todays-attendance-hro", "manage-users": "manage-users-hro", "mark-attendance-hro": "mark-attendance", "comp-off-manager": "comp-off-manager-hro", "hr-reports": "hr-reports-hro", "hr-home": "hrms", "leave-operations": "leave-operations-hro", "attendance-operations": "attendance-operations-hro"};
sr_hrms.hro_routes['hr-policy-setup'] = 'hr-policy-setup';
sr_hrms.hro_routes['payroll-readiness'] = 'payroll-readiness';
sr_hrms.hro_routes['payroll-center'] = 'payroll-center';
sr_hrms.hro_routes['employee-360'] = 'employee-360';
sr_hrms.can_show_task = function(route) {
  if (['payroll-center','payroll-readiness'].includes(route)) return frappe.session.user === 'Administrator' ||
    ['HR HRO','Admin HRO','HR Manager HRO','Accounts Manager HRO'].some(role => frappe.user.has_role(role));
  if (frappe.boot?.employee_owned_hrms_access && ['manage-users','manage-users-hro'].includes(route)) return false;
  if (['manage-users', 'manage-users-hro'].includes(route) || String(route).split('/')[0] === 'company') {
    return frappe.boot?.hro_user_type === 'Admin HRO';
  }
  return route !== 'hr-policy-setup' || ['HR HRO', 'Admin HRO'].includes(frappe.boot?.hro_user_type);
};
sr_hrms.hro_route = function(route) {
  const parts = String(route || "").split("/");
  parts[0] = sr_hrms.hro_routes[parts[0]] || parts[0];
  if (parts.length === 1 && parts[0] === 'employee' &&
      frappe.boot?.hro_user_type === 'Employee HRO' && frappe.boot.hro_employee) {
    return 'employee/' + encodeURIComponent(frappe.boot.hro_employee);
  }
  return parts.join("/");
};
sr_hrms.is_hro_route = function() {
  const parts = (frappe.get_route ? frappe.get_route() : null) || [];
  const managed = new Set(Object.values(sr_hrms.hro_routes));
  return parts.some(p => /(?: HRO|-hro)$/.test(String(p)) ||
    managed.has(String(p).toLowerCase().replace(/\s+/g, '-')));
};

sr_hrms.hro_routes['joining'] = 'joining';
sr_hrms.hro_routes['joining-settings'] = 'joining-settings';
sr_hrms.hro_routes['joining-checklist-template'] = 'joining-checklist-template';
sr_hrms.hro_routes['warnings-pip'] = 'warnings-pip';
sr_hrms.hro_routes['performance-settings'] = 'performance-settings';

sr_hrms.hro_routes['appointment-letters'] = 'appointment-letters';

sr_hrms.hro_routes['asset-management'] = 'asset-management';

sr_hrms.hro_routes['exit-clearance'] = 'exit-clearance';

sr_hrms.hro_routes['letterhead-studio'] = 'letterhead-studio';

sr_hrms.hro_routes['employee-requests'] = 'employee-requests';

Object.assign(sr_hrms.hro_routes, {"hr-policy-assignment":"hr-policy-assignment", "early-departure-request":"early-departure-request", "overtime-approval":"overtime-approval", "work-schedule-exception":"work-schedule-exception"});
