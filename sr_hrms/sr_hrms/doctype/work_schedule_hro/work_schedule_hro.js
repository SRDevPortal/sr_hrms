(() => {
  const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
  const esc = value => frappe.utils.escape_html(String(value));
  const simple = frm => frm.doc.schedule_type === 'Weekly' && Number(frm.doc.cycle_length_weeks) === 1 &&
    (frm.doc.schedule_days || []).every(row => Number(row.cycle_week_number) === 1 && days.includes(row.day_of_week)) &&
    new Set((frm.doc.schedule_days || []).map(row => row.day_of_week)).size === (frm.doc.schedule_days || []).length;

  function render(frm) {
    const field = frm.fields_dict.working_days_picker;
    if (!field) return;
    const enabled = simple(frm);
    frm.toggle_display('working_days_picker', enabled);
    frm.toggle_display('schedule_days', !enabled || frm.__show_day_details);
    if (!enabled) return;
    const writable = Boolean(frm.perm?.[0]?.write || (frm.is_new() && frm.perm?.[0]?.create));
    const rows = new Map((frm.doc.schedule_days || []).map(row => [row.day_of_week, row]));
    field.$wrapper.html(`<div class="hr-working-days"><p>Tick the days employees work. Unticked days are weekly offs. Check the expected hours for each working day.</p><div class="hr-working-day-grid">${days.map(day => {
      const row = rows.get(day), checked = Boolean(row?.is_working_day);
      return `<div class="hr-working-day ${checked ? 'is-working' : ''}"><label><input type="checkbox" data-day="${day}" ${checked ? 'checked' : ''} ${writable ? '' : 'disabled'}> ${esc(__(day))}</label><span class="hr-day-state">${checked ? 'Working day' : 'Weekly off'}</span>${checked ? `<label class="hr-day-hours">Hours<input type="number" aria-label="${day} working hours" data-hours-day="${day}" min="0.01" step="0.5" value="${Number(row.expected_working_hours ?? 8)}" ${writable ? '' : 'disabled'}></label>` : ''}</div>`;
    }).join('')}</div><p class="text-muted">Newly selected days start at 8 hours; change this to match your company schedule. At least one working day is required.</p><button type="button" class="btn btn-default btn-sm hr-day-details">${frm.__show_day_details ? 'Hide' : 'Show'} detailed day settings</button></div>`);
    field.$wrapper.find('[data-day]').on('change', async function () {
      const day = this.dataset.day;
      // Store all seven days explicitly so payroll can recognise weekly offs.
      for (const weekday of days) {
        if (!(frm.doc.schedule_days || []).some(row => row.day_of_week === weekday)) {
          frm.add_child('schedule_days', {cycle_week_number: 1, day_of_week: weekday, is_working_day: 0, expected_working_hours: 0});
        }
      }
      const row = frm.doc.schedule_days.find(row => row.day_of_week === day);
      await frappe.model.set_value(row.doctype, row.name, {
        is_working_day: this.checked ? 1 : 0,
        expected_working_hours: this.checked ? (row.expected_working_hours || 8) : 0,
        ...(!this.checked ? {shift_type: null} : {}),
      });
      frm.refresh_field('schedule_days');
      render(frm);
    });
    field.$wrapper.find('[data-hours-day]').on('change', async function () {
      const row = frm.doc.schedule_days.find(row => row.day_of_week === this.dataset.hoursDay);
      await frappe.model.set_value(row.doctype, row.name, 'expected_working_hours', Number(this.value));
      frm.refresh_field('schedule_days');
    });
    field.$wrapper.find('.hr-day-details').on('click', () => {
      frm.__show_day_details = !frm.__show_day_details;
      render(frm);
    });
  }
  frappe.ui.form.on('Work Schedule HRO', {refresh: render, schedule_type: render, cycle_length_weeks: render});
  frappe.ui.form.on('Work Schedule Day HRO', {
    is_working_day: render, expected_working_hours: render, day_of_week: render,
    cycle_week_number: render, schedule_days_remove: render,
  });
})();
