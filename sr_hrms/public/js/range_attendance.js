// One instance per page visit. Keep row overrides separate from the common settings.
window.renderAttendanceRange = function (root, date, onSaved, initialMonth = true) {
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
        <div class="am-mode"><button data-mode="month">Monthly view</button><button data-mode="range">Date range</button></div>
        <section class="ar-panel am-register">
          <div class="am-tools">
          <div class="am-switch"><button data-shift="-1" aria-label="Previous month">‹</button><input name="month" aria-label="Attendance month" type="month" min="1000-01" max="${today.slice(0, 7)}"><button data-shift="1" data-month-next aria-label="Next month">›</button></div>
          <div class="ar-line am-range-only"><h2>Employees</h2><strong class="ar-count" data-count></strong></div>
          <label class="ar-search"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg><input type="search" placeholder="Search by name or employee code" aria-label="Find employee"></label>
          <select name="department" aria-label="Department"><option value="">All departments</option></select>
          </div>
          <div class="am-month-only">
            <div class="am-legend">${[
              ['present', 'P', 'Present'],
              ['absent', 'A', 'Absent'],
              ['half', '½', 'Half day'],
              ['leave', 'L', 'Leave'],
              ['open', '+', 'Unmarked'],
              ['unavailable', '–', 'Unavailable'],
            ]
              .map(
                ([type, symbol, label]) => `<label><span class="am-${type}">${symbol}</span>${label}</label>`,
              )
              .join('')}</div>
            <div class="am-scroll" tabindex="0" aria-label="Monthly attendance grid"></div>
            <div class="am-page"><button data-am-all disabled>Select open cells on page</button><button data-page="-1" hidden>Previous</button><span data-page-info></span><button data-page="1" hidden>Next</button><button data-clear>Clear selection</button></div>
            <small data-detail aria-live="polite"></small>
          </div>
          <div class="ar-line ar-all am-range-only"><label><input type="checkbox" data-all> Select all shown</label><button type="button" data-clear>Clear selection</button></div>
          <div class="ar-people am-range-only">Loading employees…</div>
        </section>
        <section class="ar-panel" data-common>
          <div class="am-range-only"><div class="ar-line"><h2>Date range</h2><strong class="ar-count" data-days></strong></div>
          <div class="ar-cols"><label>From date<input name="from_date" type="date"></label><label>To date<input name="to_date" type="date"></label></div>
          <small data-date-hint>Select up to 31 days, ending today or earlier.</small>
          <hr></div><div class="ar-line"><h2>Attendance details</h2><strong class="ar-count am-month-only" data-selection></strong></div><div class="am-entry"><div>
          <div class="ar-choice" role="radiogroup" aria-label="Attendance status">${statuses.map((s, i) => `<label><input type="radio" name="status" value="${s}" ${i ? '' : 'checked'}><span>${s}</span></label>`).join('')}</div>
          </div><div>${timeFields}</div>
          <label class="ar-reason">Reason <em>*</em><textarea name="reason" maxlength="400" rows="2" placeholder="Reason for marking attendance" required></textarea></label></div>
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
  let monthly = true,
    period = null,
    page = 0;
  const picked = new Map(),
    pageSize = 20;

  const codes = {
    Present: 'P',
    Absent: 'A',
    'Half Day': '½',
    'On Leave': 'L',
    'Weekly Off': 'WO',
    'Holiday HRO': 'H',
    'Work From Home': 'WF',
    'Needs Review': '?',
  };
  const kinds = { Present: 'present', Absent: 'absent', 'Half Day': 'half', 'On Leave': 'leave' };
  const monthLabel = (month) =>
    new Date(month + '-01T12:00:00').toLocaleString('en-GB', { month: 'long', year: 'numeric' });
  const pickedCount = () => Array.from(picked.values()).reduce((n, days) => n + days.size, 0);
  const selectedDates = (employee) => [...picked.get(employee)].sort();
  function clearDays() {
    picked.clear();
    selected.clear();
    overrides = {};
    tickets = [];
  }
  function renderMonth() {
    if (!period) return;
    const start = value('month');
    const days = Array.from(
      { length: Number(period.last.slice(-2)) },
      (_, i) => start + '-' + String(i + 1).padStart(2, '0'),
    );
    const term = el('[type=search]').val().trim().toLowerCase();
    const matches = roster.filter(
      (r) =>
        (!value('department') || r.department === value('department')) &&
        [r.employee_name, r.employee_number, r.name].join(' ').toLowerCase().includes(term),
    );
    const pages = Math.max(1, Math.ceil(matches.length / pageSize));
    page = Math.min(page, pages - 1);
    const shown = matches.slice(page * pageSize, (page + 1) * pageSize);
    const hidden = pickedCount() - shown.reduce((n, r) => n + (picked.get(r.name)?.size || 0), 0);
    const eligible = (row, day) => row.active && day >= row.start && day <= row.end && !row.records[day];
    const selectedOn = (row, day) => picked.get(row.name)?.has(day);
    const columns = days.map((day) => {
      const weekday = new Date(day + 'T12:00:00').toLocaleString('en-GB', { weekday: 'short' });
      const available = shown.filter((row) => eligible(row, day));
      return `<th scope="col" class="${day === today ? 'am-today' : ''}"><button type="button" data-column="${day}" title="Select open cells on ${day} on this page" ${available.length ? '' : 'disabled'} aria-pressed="${!!available.length && available.every((r) => selectedOn(r, day))}"><span>${weekday}</span>${day.slice(-2)}</button></th>`;
    });
    const rows = shown.map((r) => {
      const name = esc(r.employee_name || r.name);
      const dates = days.filter((d) => eligible(r, d));
      const cells = days.map((d) => {
        const item = r.records[d],
          active = eligible(r, d),
          checked = !!selectedOn(r, d);
        const status =
          item?.status ||
          (d > today ? 'Future' : !r.active ? 'Inactive' : !active ? 'Outside employment' : 'Not marked');
        const label = esc(
          (r.employee_name || r.name) +
            ' · ' +
            d +
            ' · ' +
            status +
            (item?.locked ? ' · Locked' : '') +
            (item?.hours ? ' · ' + item.hours + ' h' : ''),
        );
        const symbol = item ? codes[status] || '•' : checked ? '✓' : active ? '+' : '–';
        return `<td class="${d === today ? 'am-today' : ''}"><button type="button" title="${label}" aria-label="${label}" class="am-cell am-${item ? kinds[status] || 'other' : active ? 'open' : 'unavailable'}" ${active ? `data-cell="${d}" aria-pressed="${checked}"` : item ? 'data-record' : 'disabled'}>${symbol}</button></td>`;
      });
      const records = Object.values(r.records);
      const count = (status) => records.filter((v) => v.status === status).length;
      return `<tr data-employee="${esc(r.name)}"><th scope="row"><label><input type="checkbox" data-whole aria-label="Select open dates for ${name}" ${dates.length ? '' : 'disabled'} ${dates.length && dates.every((d) => selectedOn(r, d)) ? 'checked' : ''}><span><b title="${name}">${name}</b><small>${esc(r.employee_number || r.name)} · ${r.active ? count('Present') + ' P / ' + count('Absent') + ' A' : 'Inactive'}</small></span></label></th>${cells.join('')}</tr>`;
    });
    const box = el('.am-scroll'),
      left = box.scrollLeft(),
      top = box.scrollTop();
    const active = document.activeElement;
    const focusIndex = box.find('button,input').index(active);
    box.html(
      rows.length
        ? `<table aria-label="Attendance for ${monthLabel(start)}"><thead><tr><th scope="col">Employee <small>${matches.length} matching</small></th>${columns.join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`
        : '<p>No matching employees for this month.</p>',
    );
    if (focusIndex >= 0) box.find('button,input')[focusIndex]?.focus({ preventScroll: true });
    box.scrollLeft(left).scrollTop(top);
    el('[data-page-info]').text(matches.length > pageSize ? `Page ${page + 1} of ${pages}` : '');
    el('[data-page]').each((_, btn) => {
      btn.hidden = pages === 1;
      btn.disabled = Number(btn.dataset.page) < 0 ? !page : page + 1 >= pages;
    });
    el('[data-am-all]').prop('disabled', !box.find('[data-cell]').length);
    el('[data-am-all]').text(
      box.find('[data-cell][aria-pressed=false]').length ? 'Select open cells on page' : 'Deselect page',
    );
    el('[data-detail]').text(
      hidden
        ? hidden + ' selected entries outside this view will also be reviewed.'
        : 'Select + for one day, a date above for this page, or a checkbox for all open days of one employee.',
    );
    el('[data-whole]').each((_, node) => {
      node.indeterminate = !node.checked && picked.has(node.closest('tr').dataset.employee);
    });
    update();
  }
  function selectCells(cells) {
    const include = cells.filter('[aria-pressed=false]').length > 0;
    cells.each((_, btn) => {
      const id = btn.closest('tr').dataset.employee,
        day = btn.dataset.cell;
      const dates = picked.get(id) || new Set();
      if (include) dates.add(day);
      else dates.delete(day);
      if (dates.size) picked.set(id, dates);
      else picked.delete(id);
      delete overrides[id + '|' + day];
    });
    selected = new Set(picked.keys());
    renderMonth();
  }
  function changeMonth(month) {
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month) || month > today.slice(0, 7) || month < '1000-01') {
      field('month').val(period?.first.slice(0, 7) || today.slice(0, 7));
      return;
    }
    clearDays();
    period = null;
    page = 0;
    field('month').val(month);
    field('from_date').val(month + '-01');
    field('to_date').val(
      month === today.slice(0, 7)
        ? today
        : new Date(Date.UTC(+month.slice(0, 4), +month.slice(5), 0)).toISOString().slice(0, 10),
    );
    el('[data-shift="-1"]').prop('disabled', month === '1000-01');
    el('[data-month-next]').prop('disabled', month === today.slice(0, 7));
    el('.am-scroll').html('<p>Loading attendance…</p>').scrollLeft(0);
    el('[data-detail]').text('');
    el('[data-am-all]').prop('disabled', true);
    el('[data-page]').prop('hidden', true);
    el('[data-page-info]').empty();
    reload();
  }
  function mode(isMonth) {
    monthly = isMonth;
    clearDays();
    period = null;
    root.toggleClass('ar-monthly', monthly);
    el('[data-mode]').each((_, btn) =>
      btn.setAttribute('aria-pressed', String((btn.dataset.mode === 'month') === monthly)),
    );

    el('[data-new]').text(monthly ? 'Return to month' : 'Start another range');
    if (monthly) changeMonth(value('month') || date.slice(0, 7));
    else {
      el('input[type=date]').val(date);
      reload();
    }
  }
  root
    .on('click.range', '[data-mode]', function () {
      if ((this.dataset.mode === 'month') !== monthly) mode(!monthly);
    })
    .on('change.range', '[name=month]', function () {
      changeMonth(this.value);
    })
    .on('click.range', '[data-shift]', function () {
      const [year, month] = value('month').split('-').map(Number);
      changeMonth(
        new Date(Date.UTC(year, month - 1 + Number(this.dataset.shift), 1)).toISOString().slice(0, 7),
      );
    })
    .on('click.range', '[data-page]', function () {
      page += Number(this.dataset.page);
      renderMonth();
    })
    .on('click.range', '[data-cell]', function () {
      selectCells($(this));
    })
    .on('click.range', '[data-record]', function () {
      el('[data-detail]').text(this.title + ' · Recorded attendance is read-only.');
    })
    .on('click.range', '[data-column]', function () {
      selectCells(el('[data-cell="' + this.dataset.column + '"]'));
    })
    .on('change.range', '[data-whole]', function () {
      selectCells($(this).closest('tr').find('[data-cell]'));
    })
    .on('click.range', '[data-am-all]', () => selectCells(el('[data-cell]')));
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
    if (monthly) {
      const n = pickedCount();
      const info =
        selected.size +
        ' employee' +
        (selected.size === 1 ? '' : 's') +
        ' · ' +
        n +
        ' selected ' +
        (n === 1 ? 'day' : 'days');
      el('[data-selection]').text(info);
      if (view === 'setup' && !busy) summary(n ? info : 'Select dates in the monthly register');
      return;
    }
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
    if (monthly) {
      page = 0;
      renderMonth();
      return;
    }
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
      const result = monthly
        ? await api('monthly_register', { month: value('month') })
        : await api('roster', { to_date: value('to_date') });
      if (id !== sequence) return;
      if (monthly) period = result;
      const list = monthly ? result.employees : result;
      roster = monthly ? list.sort((a, b) => Number(b.active) - Number(a.active)) : list;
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
        el(monthly ? '.am-scroll' : '.ar-people').html('<button data-retry>Retry loading employees</button>');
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
      clearDays();
      if (monthly) renderMonth();
      else syncSelection();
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
    .on('click.range', '[data-new]', () =>
      window.renderAttendanceRange(root, monthly ? value('from_date') : today, onSaved, monthly),
    );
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
    el('[data-context]').text(
      (monthly ? monthLabel(value('month')) : value('from_date') + ' – ' + value('to_date')) +
        ' · ' +
        value('reason'),
    );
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
            ...(monthly ? { selected_dates: selectedDates(employee) } : {}),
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
  mode(initialMonth);
};
