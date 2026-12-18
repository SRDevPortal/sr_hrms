frappe.pages['attendance-range'].on_page_load = function (wrapper) {
  sr_hrms.hro_routes['attendance-range'] = 'attendance-range';
  $(document).trigger('buopso-home-ready');
  $(wrapper).addClass('ar-page');
  const page = frappe.ui.make_app_page({
    parent: wrapper,
    title: __('Multi-day attendance'),
    single_column: true,
  });
  const root = $('<div class="ar-workspace">').appendTo(page.main);
  wrapper.loadRange = async function () {
    const date = frappe.route_options?.attendance_date || frappe.datetime.get_today();
    await frappe.require([
      '/assets/sr_hrms/css/attendance_range.css',
      '/assets/sr_hrms/js/range_attendance.js',
    ]);
    if (!root.children().length || wrapper.rangeSaved) {
      wrapper.rangeSaved = false;
      window.renderAttendanceRange(root, date, () => {
        wrapper.rangeSaved = true;
      });
    }
  };
};
frappe.pages['attendance-range'].on_page_show = (wrapper) => wrapper.loadRange();
