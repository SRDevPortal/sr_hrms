// Presentation only. Keep the native controls and their visibility and write rules.
(() => {
  const labels = {
    employee_section: 'Employee and payment',
    employee: 'Employee',
    employee_name: 'Employee name',
    effective_from: 'Start date',
    effective_to: 'End date',
    payment_mode: 'Payment method',
    pf_section: 'Provident fund (PF)',
    pf_applicable: 'Deduct PF',
    pf_percent: 'PF rate (%)',
    pf_wage_limit_applicable: 'Limit PF wages',
    pf_wage_limit: 'PF wage ceiling',
    tds_section: 'Income tax (TDS)',
    tds_applicable: 'Deduct TDS',
    tds_monthly_amount: 'Monthly TDS',
    other_section: 'Other deductions and notes',
    professional_tax_applicable: 'Professional tax',
    esi_applicable: 'Employee state insurance (ESI)',
    remarks: 'Notes',
  };
  const hints = {
    effective_from: '',
    effective_to: 'Leave blank for an ongoing profile.',
    payment_mode: 'Saving does not transfer funds.',
    pf_applicable: '',
    pf_percent: '',
    pf_wage_limit: 'Maximum wage used to calculate PF.',
    tds_applicable: '',
    tds_monthly_amount: '',
    tax_regime: 'Enter the employee’s chosen regime.',
  };
  function identity(frm) {
    const page = $(frm.page.wrapper);
    const doc = frm.doc;
    const banner = page.find('.ep-person');
    const display = doc.employee_name || doc.employee || __('Choose an employee');
    banner.find('.ep-person-name').text(display);
    for (const key of ['employee_name', 'company', 'currency']) {
      const control = frm.fields_dict[key];
      if (control) control.$wrapper.toggleClass('ep-in-summary', Boolean(control.df.read_only && doc[key]));
    }
    banner.find('.ep-meta').text([doc.employee, doc.company, doc.currency].filter(Boolean).join(' · '));
    banner.find('.ep-avatar').text(
      !doc.employee
        ? '+'
        : display
            .trim()
            .split(/\s+/)
            .slice(0, 2)
            .map((part) => part.charAt(0))
            .join('')
            .toUpperCase()
    );
    banner.find('.ep-payment').text(doc.payment_mode || __('Not set'));
    banner
      .find('.ep-period')
      .text(
        doc.effective_from
          ? frappe.datetime.str_to_user(doc.effective_from) +
              ' – ' +
              (doc.effective_to ? frappe.datetime.str_to_user(doc.effective_to) : __('Ongoing'))
          : __('Choose start date')
      );
  }
  const events = {
    refresh(frm) {
      const page = $(frm.page.wrapper);
      if (!page.hasClass('ep-form') && window.innerWidth >= 992) frm.page.sidebar.hide();
      page.addClass('ep-page ep-form');
      page.find('.ep-code').remove();
      if (!frm.is_new())
        $('<small class="ep-code">')
          .text(__('Profile ID') + ' · ' + frm.doc.name)
          .appendTo(page.find('.form-page [data-fieldname=__section_1] > .section-body'));
      frm.page.set_title(frm.is_new() ? __('New payroll profile') : __('Payroll profile'));
      for (const [field, label] of Object.entries(labels)) {
        if (field.endsWith('_section')) {
          const head = page.find('.form-section[data-fieldname="' + field + '"] > .section-head');
          head
            .contents()
            .filter((_, node) => node.nodeType === 3)
            .remove();
          head.prepend(document.createTextNode(__(label)));
        } else if (frm.fields_dict[field]) frm.set_df_property(field, 'label', __(label));
      }
      for (const [field, hint] of Object.entries(hints)) {
        if (frm.fields_dict[field]) frm.set_df_property(field, 'description', hint ? __(hint) : '');
      }
      const layout = $(frm.layout.wrapper);
      layout.children('.ep-person').remove();
      const banner = $(
        '<div class="ep-person"><span class="ep-avatar" aria-hidden="true"></span><div class="ep-id"><strong class="ep-person-name"></strong><small class="ep-meta"></small></div><div><small class="ep-dates-label"></small><b class="ep-period"></b></div><div><small class="ep-method-label"></small><b class="ep-payment"></b></div></div>'
      ).prependTo(layout);
      banner.find('.ep-dates-label').text(__('Effective dates'));
      banner.find('.ep-method-label').text(__('Payment method'));
      identity(frm);
    },
  };
  for (const key of [
    'employee',
    'employee_name',
    'company',
    'currency',
    'effective_from',
    'effective_to',
    'payment_mode',
  ])
    events[key] = identity;
  frappe.ui.form.on('Employee Payroll Profile', events);
})();
