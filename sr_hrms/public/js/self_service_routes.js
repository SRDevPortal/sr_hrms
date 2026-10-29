// Redirect before ListView constructs linked-master metadata requests.
(() => {
  const factory = frappe.views?.ListFactory?.prototype;
  if (!factory || factory._hrms_self_service_redirect) return;
  factory._hrms_self_service_redirect = true;
  const beforeShow = factory.before_show;
  factory.before_show = function () {
    if (frappe.boot?.hro_user_type === 'Employee HRO' &&
        this.route?.[0] === 'List' && this.route[1] === 'Employee') {
      frappe.route_flags.replace_route = true;
      if (frappe.boot.hro_employee) {
        frappe.set_route('Form', 'Employee', frappe.boot.hro_employee);
      } else {
        frappe.set_route('hrms');
      }
      return false;
    }
    return beforeShow?.call(this);
  };
})();
