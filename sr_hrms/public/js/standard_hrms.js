// Old custom workspaces are replaced by the native HRMS workspaces.
(() => {
  if (frappe.boot?.sr_hrms_company) {
    frappe.defaults.set_user_default_local("Company", frappe.boot.sr_hrms_company);
  }
  const routes = {
    "hr-home-hro": "hr",
    "hrms": "hr",
    "hrms-hro": "hr",
    "attendance-operations-hro": "shift-&-attendance",
    "hr-reports-hro": "hr",
    "hr-setup-hro": "hr",
    "leave-operations-hro": "leaves",
    "payroll-operations-hro": "payroll",
    "people-operations-hro": "employee-lifecycle",
    "manage-users-hro": "user",
    "absence-hro": "leave-application",
    "attendance-correction-hro": "attendance-request",
    "comp-off-manager-hro": "compensatory-leave-request",
    "employee-attendance-summary-hro": "attendance",
    "holiday-calendar-hro": "holiday-list",
    "mark-attendance-hro": "mark-attendance",
    "monthly-leave-closing-hro": "leaves",
    "todays-attendance-hro": "attendance",
  };
  function redirectLegacyHome() {
    const route = frappe.get_route();
    const key = route[0] === "Workspaces" && route.length === 2
      ? frappe.router.slug(route[1]) : route.length === 1 ? route[0] : null;
    if (key && routes[key]) {
      frappe.set_route(routes[key]);
    }
  }
  frappe.router.on("change", redirectLegacyHome);
  $(redirectLegacyHome);
})();
