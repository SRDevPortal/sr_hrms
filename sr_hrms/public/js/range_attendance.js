// Range previews are independent of any unsaved single-day edits.
window.openAttendanceRange = function (date, refresh) {
  const api = async (method, args) =>
    (
      await frappe.call({
        method: 'sr_hrms.api.range_attendance.' + method,
        type: 'POST',
        args,
      })
    ).message;
  const esc = (value) => frappe.utils.escape_html(String(value ?? ''));
  const dialog = new frappe.ui.Dialog({
    title: __('Mark a date range'),
    size: 'extra-large',
    fields: [{ fieldname: 'range_body', fieldtype: 'HTML' }],
  });
  const root = dialog.fields_dict.range_body.$wrapper;
  const statusOptions = ['Present', 'Half Day', 'Absent'].map((x) => `<option>${x}</option>`).join('');
  const times = `<label>IN<input class="form-control" type="time" name="manual_in"></label>
    <label>OUT<input class="form-control" type="time" name="manual_out"></label>
    <label><input type="checkbox" name="overnight"> Next day</label>
    <label>Unpaid break (min)<input type="number" min="0" max="1439" class="form-control" name="break_minutes" value="0"></label>`;
  root.html(`<style>.range-fields{display:flex;flex-wrap:wrap;gap:12px;align-items:center}
    .range-fields label{flex:1;min-width:105px}.range-grid td{vertical-align:middle!important}
    .range-grid input:not([type=checkbox]),.range-grid select{min-width:105px}
    .range-grid .range-result{min-width:160px}.range-people label{display:block;padding:4px}</style>
    <fieldset><div class="range-fields"><label>From date<input type="date" class="form-control" name="from_date"></label>
    <label>To date<input type="date" class="form-control" name="to_date"></label>
    <label>Department<select class="form-control" name="department"></select></label>
    <label>Find employee<input class="form-control" type="search" placeholder="Name or code"></label></div>
    <label><input type="checkbox" data-all> Select filtered employees</label> · <b data-count></b>
    <div class="range-people" style="max-height:140px;overflow:auto"></div>
    <div class="range-fields" data-common><label>Status<select class="form-control" name="status">${statusOptions}</select></label>${times}</div>
    <small>Up to 31 days. Use zero for paid lunch. Adjust individual rows during review. Existing attendance and punches are preserved.</small>
    <label style="display:block">Reason<input maxlength="400" class="form-control" name="reason" placeholder="Required for every change"></label>
    <div data-grid></div></fieldset>
    <div class="range-fields" style="margin-top:14px"><button class="btn btn-default" data-preview>Preview</button>
    <button class="btn btn-primary" data-save disabled>Confirm and save</button><strong aria-live="polite" data-summary></strong></div>`);
  dialog.show();
  const field = (key, scope = root) => scope.find('[name="' + key + '"]');
  const value = (key) => field(key).val();
  root.find('input[type=date]').val(date).attr('max', frappe.datetime.get_today());
  let roster = [],
    selected = new Set(),
    overrides = {},
    tickets = [],
    issues = [],
    batch,
    version = 0,
    busy = false;
  const summary = (text) => root.find('[data-summary]').text(text);
  function invalidate(reset = false) {
    tickets = [];
    version++;
    root.find('[data-save]').prop('disabled', true);
    if (reset) {
      overrides = {};
      root.find('[data-grid]').empty();
    }
    summary('Preview before saving');
  }
  function people() {
    const term = root.find('[type=search]').val().toLowerCase();
    const filtered = roster.filter(
      (r) =>
        (!value('department') || r.department === value('department')) &&
        [r.employee_name, r.name, r.employee_number].join(' ').toLowerCase().includes(term),
    );
    root.find('[data-count]').text(selected.size + ' selected');
    root.find('[data-all]').prop('checked', !!filtered.length && filtered.every((r) => selected.has(r.name)));
    root
      .find('.range-people')
      .html(
        filtered
          .map(
            (r) =>
              `<label><input type="checkbox" data-person="${esc(r.name)}" ${selected.has(r.name) ? 'checked' : ''}> ${esc(r.employee_name)} · ${esc(r.employee_number || r.name)} · ${esc(r.department)}</label>`,
          )
          .join('') || 'No matching employees',
      );
  }
  async function reload() {
    const end = value('to_date');
    if (!end) return;
    const list = await api('roster', { to_date: end });
    if (end !== value('to_date')) return;
    roster = list;
    selected = new Set([...selected].filter((id) => list.some((r) => r.name === id)));
    field('department').html(
      '<option value="">All departments</option>' +
        [...new Set(list.map((r) => r.department).filter(Boolean))]
          .map((x) => `<option>${esc(x)}</option>`)
          .join(''),
    );
    people();
  }
  root.on('input', '[type=search]', people).on('change', '[name=department]', people);
  root.on('change', '[data-all],[data-person]', function () {
    const inputs = this.hasAttribute('data-all') ? root.find('[data-person]') : $(this);
    inputs.each((_, el) =>
      this.checked ? selected.add(el.dataset.person) : selected.delete(el.dataset.person),
    );
    invalidate(true);
    people();
  });
  const read = (scope) =>
    Object.fromEntries(
      ['status', 'manual_in', 'manual_out', 'overnight', 'break_minutes', 'exclude'].map((k) => {
        const input = field(k, scope);
        return [k, input.is(':checkbox') ? Number(input.prop('checked')) : input.val()];
      }),
    );
  root.on('input change', '[name]', function () {
    if (this.name === 'department') return;
    const tr = $(this).closest('[data-row]');
    if (tr.length) {
      overrides[tr.attr('data-row')] = read(tr);
      invalidate();
    } else invalidate(this.name !== 'reason');
  });
  field('to_date').on('change', reload);
  function table(rows, common) {
    const names = new Map(roster.map((r) => [r.name, r.employee_name]));
    const grid = root.find('[data-grid]')
      .html(`<div class="table-responsive" style="max-height:42vh"><table class="table range-grid"><thead><tr>
      <th>Employee / date</th><th>Shift / existing</th><th>Status</th><th>IN / OUT</th><th>Next day / unpaid min</th><th>Exclude</th><th>Result</th></tr></thead><tbody></tbody></table></div>`);
    const body = grid.find('tbody');
    for (const row of rows) {
      const key = row.employee + '|' + row.date,
        v = overrides[key] || common;
      const tr = $('<tr>').attr('data-row', key).appendTo(body);
      tr.html(`<td>${esc(names.get(row.employee))}<br>${esc(row.date)}</td><td>${esc(row.shift)}<br>${esc(row.existing)}</td>
        <td><select class="form-control" name="status">${statusOptions}</select></td>
        <td><input type="time" name="manual_in"><input type="time" name="manual_out"></td>
        <td><input type="checkbox" name="overnight"> Next day<br><input type="number" name="break_minutes" min="0"></td>
        <td><input type="checkbox" name="exclude"></td>
        <td class="range-result"><b>${esc(row.state)}</b><br>${esc(row.message || (row.proposed.result || row.proposed.status) + ' · ' + row.proposed.working_hours + ' h')}</td>`);
      tr.find('[name]').each((_, el) =>
        el.type === 'checkbox' ? (el.checked = !!v[el.name]) : (el.value = v[el.name] ?? ''),
      );
    }
    issues = rows
      .filter((r) => r.state !== 'Ready')
      .map((r) => r.employee + ' ' + r.date + ' — ' + r.message);
    const count = (s) => rows.filter((r) => r.state === s).length;
    summary(['Ready', 'Skipped', 'Blocked'].map((s) => s + ' ' + count(s)).join(' · '));
    root.find('[data-save]').prop('disabled', !count('Ready'));
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    root.find('fieldset,[data-preview]').prop('disabled', true);
    try {
      await action();
    } catch (error) {
      invalidate();
      throw error;
    } finally {
      busy = false;
      root.find('fieldset,[data-preview]').prop('disabled', false);
    }
  }
  root.find('[data-preview]').on('click', () =>
    run(async () => {
      invalidate();
      if (!selected.size || !value('reason').trim()) return summary('Select employees and enter a reason.');
      const epoch = version,
        rows = [],
        common = read(root.find('[data-common]'));
      batch = undefined;
      for (const employee of selected) {
        summary('Reviewing employee ' + (tickets.length + 1) + ' of ' + selected.size);
        const result = await api('preview', {
          values: {
            ...common,
            from_date: value('from_date'),
            to_date: value('to_date'),
            employees: [employee],
            reason: value('reason'),
            batch,
            overrides: Object.fromEntries(
              Object.entries(overrides).filter(([key]) => key.startsWith(employee + '|')),
            ),
          },
        });
        if (epoch !== version) return;
        batch = result.batch;
        if (result.rows.some((r) => r.state === 'Ready')) tickets.push({ employee, ticket: result.ticket });
        rows.push(...result.rows);
      }
      table(rows, common);
    }),
  );
  root.find('[data-save]').on('click', () =>
    run(async () => {
      const pending = tickets;
      invalidate();
      let saved = 0;
      for (const [index, { employee, ticket }] of pending.entries()) {
        try {
          const result = await api('apply', { ticket });
          saved += result.saved;
          issues.push(...result.skipped.map((r) => r.employee + ' ' + r.date + ' — ' + r.message));
        } catch (e) {
          issues.push(employee + ' could not be confirmed. Check attendance and preview again.');
          for (const rest of pending.slice(index + 1)) issues.push(rest.employee + ' was not processed.');
          break;
        }
      }
      summary(saved + ' saved · Batch ' + batch);
      const grid = root.find('[data-grid]').empty();
      issues.forEach((message) => $('<div>').text(message).appendTo(grid));
      overrides = {};
      refresh();
    }),
  );
  reload();
};
