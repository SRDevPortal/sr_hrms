// One instance per page visit. Keep row overrides separate from the common settings.
window.renderAttendanceRange = function (root, date, onSaved) {
  const api = async (method, args) =>
    (await frappe.call({ method: 'sr_hrms.api.range_attendance.' + method, type: 'POST', args })).message;
  const esc = (v) => frappe.utils.escape_html(String(v ?? ''));
  const today = frappe.datetime.get_today();
  const statuses = ['Present', 'Half Day', 'Absent'];
  const statusOptions = statuses.map((s) => '<option>' + s + '</option>').join('');
  const timeFields = `
    <div class="ar-times ar-cols">
      <label>In time<input name="manual_in" type="time"></label>
      <label>Out time<input name="manual_out" type="time"></label>
      <label>Unpaid break (min)<input name="break_minutes" type="number" min="0" max="1439" value="0"></label>
    </div>
    <div class="ar-times ar-line"><label><input type="checkbox" name="overnight"> Next-day checkout</label><small>Use 0 for paid lunch.</small></div>`;
  root.off('.range').html(`
    <header class="ar-header">
      <div><a href="/app/mark-attendance">← Single-day attendance</a>
      <h1>Multi-day attendance</h1></div>
      <div class="ar-steps"><span data-step="setup"><b>1</b> Set up</span><i></i><span data-step="review"><b>2</b> Review</span><i></i><span data-step="done"><b>3</b> Saved</span></div>
    </header>
    <fieldset>
      <div data-view="setup" class="ar-layout">
        <section class="ar-panel">
          <div class="ar-line"><h2>Employees</h2><strong class="ar-count" data-count></strong></div>
          <label class="ar-search"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg><input type="search" placeholder="Search by name or employee code" aria-label="Find employee"></label>
          <select name="department" aria-label="Department"><option value="">All departments</option></select>
          <div class="ar-line ar-all"><label><input type="checkbox" data-all> Select all shown</label><button type="button" data-clear>Clear selection</button></div>
          <div class="ar-people">Loading employees…</div>
        </section>
        <section class="ar-panel" data-common>
          <div class="ar-line"><h2>Date range</h2><strong class="ar-count" data-days></strong></div>
          <div class="ar-cols"><label>From date<input name="from_date" type="date"></label><label>To date<input name="to_date" type="date"></label></div>
          <small data-date-hint>Select up to 31 days, ending today or earlier.</small>
          <hr><h2>Attendance details</h2>
          <div class="ar-choice" role="radiogroup" aria-label="Attendance status">${statuses.map((s, i) => `<label><input type="radio" name="status" value="${s}" ${i ? '' : 'checked'}><span>${s}</span></label>`).join('')}</div>
          ${timeFields}
          <label class="ar-reason">Reason <em>*</em><textarea name="reason" maxlength="400" rows="2" placeholder="Why are these days being marked together?" required></textarea></label>
        </section>
      </div>
      <div data-view="review" class="ar-panel">
        <div class="ar-line"><h2>Review attendance</h2><button data-back>Change details</button></div>
        <p data-context></p>
        <div data-totals></div>
        <div data-grid></div>
      </div>
      <div data-view="done" class="ar-panel ar-done"><h2 data-saved></h2><p data-batch></p><div data-issues></div>
        <button data-new class="ar-primary">Start another range</button></div>
    </fieldset>
    <footer class="ar-line ar-footer"><div><strong aria-live="polite" data-summary></strong>
      <small data-help></small></div><button data-preview class="ar-primary">Preview attendance →</button><button data-save class="ar-primary" disabled>Confirm and save</button></footer>`);
  const el = (s) => root.find(s),
    field = (key, scope = root) => scope.find('[name="' + key + '"]');
  const value = (k) => field(k).first().val();
  let roster = [],
    selected = new Set(),
    overrides = {},
    tickets = [],
    issues = [],
    batch,
    busy = false,
    view = 'setup',
    loading = false,
    sequence = 0;
  const summary = (text) => el('[data-summary]').text(text);
  const days = () => 1 + (Date.parse(value('to_date')) - Date.parse(value('from_date'))) / 86400000;
  const validDates = () => days() > 0 && days() <= 31 && value('to_date') <= today;
  const show = (name) => {
    view = name;
    el('[data-view]').each((_, node) => {
      node.classList.toggle('ar-hidden', node.dataset.view !== name);
    });
    el('[data-step]').each((_, node) => {
      node.classList.toggle('ar-current', node.dataset.step === name);
    });
    el('footer').toggle(name !== 'done');
    el('[data-preview]').toggle(name === 'setup');
    el('[data-save]').toggle(name === 'review');
    el('[data-help]').text(
      name === 'review'
        ? 'Only ready entries will be saved.'
        : 'Existing attendance and recorded punches are preserved.',
    );
    if (root[0].getBoundingClientRect().top < 0) root[0].scrollIntoView({ block: 'start' });
  };
  function update() {
    const n = days(),
      ok = validDates();
    el('[data-days]').text(ok ? n + (n === 1 ? ' day' : ' days') : 'Check dates');
    el('[data-date-hint]')
      .toggleClass('ar-error', !ok)
      .text(
        !ok
          ? 'Choose 1 to 31 days in order, ending today or earlier.'
          : 'Select up to 31 days, ending today or earlier.',
      );
    el('[data-count]').text(selected.size + ' selected');
    el('[data-clear]').prop('disabled', !selected.size);
    el('[data-preview]').prop('disabled', !ok || loading || !selected.size);
    if (view === 'setup' && !busy)
      summary(
        selected.size
          ? selected.size +
              (selected.size === 1 ? ' employee' : ' employees') +
              (ok ? ' × ' + n + (n === 1 ? ' day' : ' days') + ' · ' + selected.size * n + ' to review' : '')
          : 'Select employees to begin',
      );
  }
  function people() {
    const term = el('[type=search]').val().trim().toLowerCase();
    const list = roster.filter(
      (r) =>
        (!value('department') || r.department === value('department')) &&
        [r.employee_name, r.employee_number, r.name].join(' ').toLowerCase().includes(term),
    );
    el('.ar-people').html(
      list
        .map((r) => {
          const initials = (r.employee_name || r.name)
            .trim()
            .split(/\s+/)
            .slice(0, 2)
            .map((x) => x[0])
            .join('')
            .toUpperCase();
          return `<label class="ar-person"><input type="checkbox" data-person="${esc(r.name)}" ${selected.has(r.name) ? 'checked' : ''}><span class="ar-avatar">${esc(initials)}</span><span><strong>${esc(r.employee_name)}</strong><small>${esc([r.employee_number || r.name, r.department].filter(Boolean).join(' · '))}</small></span></label>`;
        })
        .join('') || '<p>No employees match these filters.</p>',
    );
    syncSelection();
  }
  function syncSelection() {
    const boxes = el('[data-person]');
    boxes.each((_, node) => {
      node.checked = selected.has(node.dataset.person);
    });
    const count = boxes.filter(':checked').length;
    el('[data-all]').prop({
      checked: !!count && count === boxes.length,
      indeterminate: count > 0 && count < boxes.length,
      disabled: !boxes.length,
    });
    update();
  }
  async function reload() {
    const id = ++sequence;
    if (!validDates()) {
      loading = false;
      update();
      return;
    }
    loading = true;
    update();
    const dept = value('department');
    try {
      const list = await api('roster', { to_date: value('to_date') });
      if (id !== sequence) return;
      roster = list;
      const ids = new Set(list.map((r) => r.name));
      selected = new Set([...selected].filter((x) => ids.has(x)));
      field('department').html(
        '<option value="">All departments</option>' +
          [...new Set(list.map((r) => r.department).filter(Boolean))]
            .sort()
            .map((x) => `<option>${esc(x)}</option>`)
            .join(''),
      );
      field('department').val(dept || '');
      if (!value('department')) field('department').val('');
      people();
    } catch (e) {
      if (id === sequence) {
        roster = [];
        selected.clear();
        el('.ar-people').html('<button data-retry>Retry loading employees</button>');
      }
    } finally {
      if (id === sequence) {
        loading = false;
        update();
      }
    }
  }
  const read = (scope) =>
    Object.fromEntries(
      ['status', 'manual_in', 'manual_out', 'overnight', 'break_minutes', 'exclude'].map((k) => {
        let input = field(k, scope);
        if (input.is(':radio')) input = input.filter(':checked');
        return [k, input.is(':checkbox') ? Number(input.prop('checked')) : input.val()];
      }),
    );
  function times(scope) {
    scope.find('.ar-times').toggle(read(scope).status !== 'Absent');
  }
  function stale() {
    tickets = [];
    el('[data-save]').hide().prop('disabled', true);
    el('[data-preview]').show().text('Update preview →');
    summary('Changes need a fresh preview');
    el('[data-totals]').empty();
  }
  root
    .on('input.range', '[type=search]', people)
    .on('change.range', '[name=department]', people)
    .on('click.range', '[data-retry]', reload)
    .on('click.range', '[data-clear]', () => {
      selected.clear();
      syncSelection();
    })
    .on('change.range', '[data-person],[data-all]', function () {
      const boxes = this.hasAttribute('data-all') ? el('[data-person]') : $(this);
      boxes.each((_, n) => {
        this.checked ? selected.add(n.dataset.person) : selected.delete(n.dataset.person);
      });
      syncSelection();
    })
    .on('change.range', '[data-common] [name]', function () {
      if (this.type === 'date') reload();
      if (this.name === 'status') times(el('[data-common]'));
      if (this.name !== 'reason' && this.type !== 'date') overrides = {};
    })
    .on('input.range change.range', '[data-row] [name]', function () {
      const tr = $(this).closest('[data-row]');
      overrides[tr.attr('data-row')] = read(tr);
      times(tr);
      stale();
      tr.find('[data-result]')
        .text(read(tr).exclude ? 'Excluded' : 'Edited')
        .attr('class', 'ar-pill');
    })
    .on('click.range', '[data-edit]', function () {
      const panel = $(this).closest('[data-row]').find('.ar-adjust');
      panel.toggle();
      $(this)
        .text(panel.is(':visible') ? 'Close' : 'Edit')
        .attr('aria-expanded', String(panel.is(':visible')));
    })
    .on('click.range', '[data-back]', () => {
      tickets = [];
      show('setup');
      el('[data-preview]').text('Preview attendance →');
      update();
    })
    .on('click.range', '[data-new]', () => window.renderAttendanceRange(root, today, onSaved));
  function table(rows, common) {
    const names = new Map(roster.map((r) => [r.name, r.employee_name]));
    const grid = el('[data-grid]').empty();
    for (const row of rows) {
      const key = row.employee + '|' + row.date,
        v = overrides[key] || common;
      const detail =
        row.message ||
        (v.status === 'Absent'
          ? 'No work hours'
          : v.manual_in +
            ' – ' +
            v.manual_out +
            (v.overnight ? ' (+1 day)' : '') +
            ' · ' +
            row.proposed.working_hours +
            ' h');
      const tr = $('<article>').attr('data-row', key).appendTo(grid);
      tr.html(`<div class="ar-item">
        <div><strong>${esc(names.get(row.employee))}</strong><small>${esc(row.date)} · ${esc(row.shift || 'No shift shown')}</small></div>
        <div><strong>${esc(v.status)}</strong> <small class="ar-existing">Existing · ${esc(row.existing || 'None')}</small><small>${esc(detail)}</small></div>
        <span data-result class="ar-pill ar-${row.state}">${esc(row.state)}</span>
        <button data-edit aria-expanded="false">Edit</button>
        <label><input type="checkbox" name="exclude"> Exclude</label></div>
        <div class="ar-adjust" style="display:none"><label>Status<select name="status">${statusOptions}</select></label>${timeFields}</div>`);
      tr.find('[name]').each((_, node) => {
        node.type === 'checkbox' ? (node.checked = !!v[node.name]) : (node.value = v[node.name] ?? '');
      });
      times(tr);
    }
    issues = rows
      .filter((r) => r.state !== 'Ready')
      .map((r) => names.get(r.employee) + ' · ' + r.date + ' — ' + r.message);
    const count = (s) => rows.filter((r) => r.state === s).length;
    el('[data-totals]').html(
      ['Ready', 'Skipped', 'Blocked']
        .map((s) => `<span class="ar-pill ar-${s}">${s} ${count(s)}</span>`)
        .join(''),
    );
    el('[data-context]').text(value('from_date') + ' – ' + value('to_date') + ' · ' + value('reason'));
    show('review');
    summary(count('Ready') + ' of ' + rows.length + ' entries ready');
    el('[data-save]').prop('disabled', !count('Ready'));
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    el('fieldset,[data-preview],[data-save]').prop('disabled', true);
    try {
      await action();
    } catch (error) {
      tickets = [];
      summary('Unable to finish. Check the details and preview again.');
    } finally {
      busy = false;
      el('fieldset').prop('disabled', false);
      update();
    }
  }
  el('[data-preview]').on('click', () => {
    if (!selected.size || !validDates() || loading) return;
    if (!value('reason').trim()) {
      field('reason').trigger('focus');
      return summary('Enter a reason before previewing.');
    }
    const common = read(el('[data-common]'));
    if (common.status !== 'Absent' && (!common.manual_in || !common.manual_out)) {
      field(!common.manual_in ? 'manual_in' : 'manual_out', el('[data-common]')).trigger('focus');
      return summary('Enter both in and out times.');
    }
    run(async () => {
      tickets = [];
      batch = undefined;
      const rows = [];
      let i = 0;
      for (const employee of selected) {
        summary('Reviewing employee ' + ++i + ' of ' + selected.size);
        const result = await api('preview', {
          values: {
            ...common,
            from_date: value('from_date'),
            to_date: value('to_date'),
            employees: [employee],
            reason: value('reason'),
            batch,
            overrides: Object.fromEntries(
              Object.entries(overrides).filter(([k]) => k.startsWith(employee + '|')),
            ),
          },
        });
        batch = result.batch;
        if (result.rows.some((r) => r.state === 'Ready')) tickets.push({ employee, ticket: result.ticket });
        rows.push(...result.rows);
      }
      table(rows, common);
    });
  });
  el('[data-save]').on('click', () =>
    run(async () => {
      const pending = tickets;
      tickets = [];
      let saved = 0;
      for (const [index, { employee, ticket }] of pending.entries()) {
        summary('Saving employee ' + (index + 1) + ' of ' + pending.length);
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
      show('done');
      el('[data-saved]').text(saved + ' saved' + (issues.length ? ' · ' + issues.length + ' to review' : ''));
      el('[data-batch]').text('Batch ID ' + batch + ' · Use this ID in Attendance History.');
      issues.forEach((msg) => $('<p>').text(msg).appendTo(el('[data-issues]')));
      onSaved();
    }),
  );
  el('input[type=date]').val(date).attr('max', today);
  show('setup');
  reload();
};
