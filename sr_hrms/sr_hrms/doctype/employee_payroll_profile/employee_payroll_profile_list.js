// Keep the native list's selection, document links, filters and permission checks.
(() => {
  const dt = 'Employee Payroll Profile';
  const settings = (frappe.listview_settings[dt] ||= {});
  const previous = settings.refresh;
  settings.add_fields = [
    ...new Set([
      ...(settings.add_fields || []),
      'employee',
      'employee_name',
      'company',
      'effective_from',
      'effective_to',
      'status',
      'payment_mode',
      'pf_applicable',
      'tds_applicable',
      'esi_applicable',
      'professional_tax_applicable',
    ]),
  ];
  const date = (v) => (v ? frappe.datetime.str_to_user(v) : '—');
  function cell(parent, label, text) {
    return $('<div class="ep-cell">').attr('data-label', __(label)).text(text).appendTo(parent);
  }
  function build(left, doc) {
    const subject = left.children('.list-subject');
    const a = subject.find('a[data-name]').first();
    if (!subject.length || (doc && !a.length)) return;
    left.addClass('ep-grid').children('.ep-cell').remove();
    if (!doc) {
      subject
        .find('[data-sort-by]')
        .attr('data-sort-by', 'employee_name')
        .attr('title', __('Sort by employee'))
        .text(__('Employee'));
      for (const [label, field] of [
        ['Effective dates', 'effective_from'],
        ['Payment', 'payment_mode'],
        ['Deductions'],
        ['Status', 'status'],
      ]) {
        const el = cell(left, label, __(label));
        if (field) el.attr('data-sort-by', field);
      }
      return;
    }
    const name = doc.employee_name || doc.employee_employee_name || doc.employee || doc.name;
    a.text(name)
      .attr('title', name + ' · ' + doc.name)
      .addClass('ep-name');
    subject.find('.ep-open').remove();
    $('<a class="ep-open">').attr('href', a.attr('href')).text(__('Open profile')).appendTo(subject);
    $('<small>').text([doc.employee, doc.company].filter(Boolean).join(' · ')).appendTo(a);
    const period = cell(left, 'Dates', date(doc.effective_from));
    $('<small>')
      .text(doc.effective_to ? __('Until') + ' ' + date(doc.effective_to) : __('No end date'))
      .appendTo(period);
    cell(left, 'Payment', doc.payment_mode || __('Not set'));
    const deductions = cell(left, 'Deductions', '').addClass('ep-deductions');
    for (const [flag, label] of [
      ['pf_applicable', 'PF'],
      ['esi_applicable', 'ESI'],
      ['tds_applicable', 'TDS'],
      ['professional_tax_applicable', 'PT'],
    ]) {
      if (Number(doc[flag])) $('<span>').text(label).appendTo(deductions);
    }
    if (!deductions.children().length) deductions.text('—');
    $('<span class="ep-pill">')
      .toggleClass('ep-active', doc.status === 'Active')
      .text(__(doc.status || '—'))
      .appendTo(cell(left, 'Status', ''));
  }
  settings.refresh = function (list) {
    previous?.call(this, list);
    const page = $(list.page.wrapper);
    if (!page.hasClass('ep-list') && window.innerWidth >= 992) list.page.sidebar.hide();
    page.addClass('ep-page ep-list');
    page
      .find('.standard-filter-section .frappe-control[data-fieldname=name] input')
      .attr('placeholder', __('Profile ID'));
    list.page.set_title(__('Payroll profiles'));
    const byId = new Map(list.data.map((doc) => [doc.name, doc]));
    const result = list.$result;
    build(result.find('.list-header-subject'));
    result.find('.list-row').each((_, el) => {
      const left = $(el).children('.level-left');
      const doc = byId.get(left.find('.list-row-checkbox').attr('data-name'));
      if (doc) build(left, doc);
    });
  };
})();
