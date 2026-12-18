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
  // The old dialog used the same script path with a different entry point.
  // Load this page independently so an asset failure never freezes Desk.
  function loadAsset(type, path) {
    const selector = '[data-attendance-asset="' + type + '"]';
    if (document.querySelector(selector)) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const asset = document.createElement(type);
      if (type === 'link') {
        asset.rel = 'stylesheet';
        asset.href = path;
      } else {
        asset.src = path;
      }
      const fail = () => {
        clearTimeout(timer);
        asset.remove();
        reject(new Error('Could not load ' + path));
      };
      const timer = setTimeout(fail, 15000);
      asset.onerror = fail;
      asset.onload = () => {
        if (type === 'script' && typeof window.renderAttendanceRange !== 'function') return fail();
        clearTimeout(timer);
        asset.dataset.attendanceAsset = type;
        resolve();
      };
      document.head.appendChild(asset);
    });
  }
  let loading = false;
  let initialized = false;
  wrapper.loadRange = async function () {
    if (loading || (initialized && !wrapper.rangeSaved)) return;
    loading = true;
    const date = frappe.route_options?.attendance_date || frappe.datetime.get_today();
    root.empty().append($('<p role="status">').text(__('Loading multi-day attendance…')));
    try {
      const version = '?page=standalone-2&v=' + encodeURIComponent(window._version_number || 'local');
      await Promise.all([
        loadAsset('link', '/assets/sr_hrms/css/attendance_range.css' + version),
        loadAsset('script', '/assets/sr_hrms/js/range_attendance.js' + version),
      ]);
      window.renderAttendanceRange(root.empty(), date, () => {
        wrapper.rangeSaved = true;
      });
      wrapper.rangeSaved = false;
      initialized = true;
    } catch (error) {
      console.error(error);
      initialized = false;
      root.empty().append(
        $('<p role="alert">').text(__('Multi-day attendance could not load. Check your connection and try again.')),
        $('<button type="button" class="btn btn-primary">').text(__('Retry')).one('click', wrapper.loadRange),
      );
    } finally {
      loading = false;
    }
  };
};
frappe.pages['attendance-range'].on_page_show = (wrapper) => wrapper.loadRange();
