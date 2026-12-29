frappe.pages['payroll-center'].on_page_load = function (wrapper) {
  if (window.sr_hrms?.hro_routes) sr_hrms.hro_routes['payroll-center'] = 'payroll-center';
  $(document).trigger('buopso-home-ready');
  const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Payroll Center'), single_column: true });
  $(wrapper).addClass('pay-center-page');
  const root = $('<div class="pay-center">').appendTo(page.main);
  const esc = (v) => frappe.utils.escape_html(String(v ?? ''));
  const api = 'sr_hrms.services.payroll_center.';
  const call = async (method, args) =>
    (await frappe.call({ method: api + method, args, type: 'POST' })).message;
  const find = (q) => root.find(q);
  let data,
    batch,
    revision = 0,
    busy = false,
    view = 'Employees',
    filter = '',
    query = '',
    selected = new Set();
  const num = (v) =>
    v == null
      ? '—'
      : Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2, minimumFractionDigits: 2 });
  const money = (v) =>
    v == null ? '—' : (data.currency === 'INR' ? '₹' : esc(data.currency) + ' ') + num(v);
  const badge = (v, tone = '') => `<span class="pc-tag ${tone}">${esc(v)}</span>`;
  const button = (name, action, primary = false, attrs = '') =>
    `<button type="button" class="btn btn-${
      primary ? 'primary' : 'default'
    }" data-pc="${action}" ${attrs}>${esc(name)}</button>`;
  const link = (title, url) => `<a class="btn btn-default" href="${esc(url)}">${esc(title)}</a>`;
  const list = (items) => (items.length ? `<ul>${items.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '');
  const safeId = (v) => encodeURIComponent(v);
  const table = (headers, rows) =>
    rows.length
      ? `<div class="pc-scroll"><table><thead><tr>${headers.map((x) => `<th>${x}</th>`).join('')}</tr></thead>
        <tbody>${rows
          .map(
            (row) => `<tr>${row.map((cell, i) => `<td data-key="${headers[i]}">${cell}</td>`).join('')}</tr>`
          )
          .join('')}</tbody></table></div>`
      : '<div class="pc-empty">No matching records.</div>';
  root.html(`<div class="pc-row pc-period"><div><h4 class="pc-company">Monthly payroll</h4><span class="pc-caption"></span></div>
        <div class="pc-group"><input aria-label="Payroll month" type="month" value="${frappe.datetime
          .get_today()
          .slice(0, 7)}">${button('Refresh', 'refresh')}</div></div>
        <div class="pc-message" role="status"></div><div class="pc-main"></div>`);
  const month = () => find('input[type=month]').val();
  const rv = async (method, args) =>
    (await frappe.call({ method: 'sr_hrms.services.payroll_review.' + method, args, type: 'POST' })).message;
  let filters = {},
    filtersOpen = false;
  let hr = false;
  function stage(n) {
    return `<div class="pc-stage">${['Check attendance', 'Review salary', 'Generate payroll']
      .map(
        (label, i) =>
          `<span class="${i === Math.max(0, Math.min(n - 1, 2)) ? 'current' : ''}"><b>${
            i + 1
          }</b> ${label}</span>`
      )
      .join('')}</div>`;
  }
  function options(values, value) {
    return [...new Set(values.filter(Boolean))]
      .sort()
      .map((v) => `<option ${v === value ? 'selected' : ''} value="${esc(v)}">${esc(v)}</option>`)
      .join('');
  }
  function controls() {
    const items = {
      branch: 'Branch',
      department: 'Department',
      designation: 'Designation',
      issue: 'Issue',
      date: 'Flagged date',
    };
    return `<div class="pc-group pc-tools pc-filters" id="pc-filters" ${
      filtersOpen ? '' : 'hidden'
    }>${Object.entries(items)
      .map(([k, label]) => {
        const choices =
          k === 'issue'
            ? [
                'Automatic absence',
                'Missing attendance',
                'Payment hold',
                'Salary change',
                'Needs confirmation',
              ]
            : k === 'date'
            ? data.rows.flatMap((r) => r.auto_dates.concat(r.missing))
            : data.rows.map((r) => r[k]);
        return `<select data-field="${k}" aria-label="${label}"><option value="">${label}</option>${options(
          choices,
          filters[k]
        )}</select>`;
      })
      .join('')}${button('Reset', 'reset')}</div><div class="pc-summary"></div>`;
  }
  function matches(r) {
    const issues = {
      'Automatic absence': r.auto_dates.length,
      'Missing attendance': r.missing.length,
      'Payment hold': r.payment_hold,
      'Salary change': r.comparison?.review,
      'Needs confirmation': r.required.length,
    };
    return Object.entries(filters).every(
      ([k, v]) =>
        !v ||
        (k === 'issue' ? issues[v] : k === 'date' ? r.auto_dates.concat(r.missing).includes(v) : r[k] === v)
    );
  }
  const pending = (group, kind) => group.filter((r) => r.proofs?.[kind] && (kind !== 'Attendance' || hr));
  function totals(group) {
    const values = group.filter((r) => r.expected);
    const sum = (k) => money(values.reduce((s, r) => s + Number(r.expected[k] || 0), 0));
    const holds = values.filter((r) => r.payment_hold);
    if (!values.length) return '';
    const figures = [
      ['Gross', sum('gross_pay')],
      ['Deductions', sum('total_deduction')],
      ['Employer share', sum('employer_contribution_total')],
      [data.complete || data.last_day ? 'Net pay' : 'Net to date', sum('net_pay')],
      ['On hold', money(holds.reduce((s, r) => s + r.expected.net_pay, 0))],
    ];
    return `<div class="pc-metrics">${figures
      .map(([label, value]) => `<div><small>${label}</small><strong>${value}</strong></div>`)
      .join('')}</div>`;
  }
  const dayLabel = (day) =>
    new Date(day + 'T00:00:00Z').toLocaleDateString('en-GB', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
      timeZone: 'UTC',
    });
  function timing(r) {
    if (!r.preview_from) return;
    const next = dayLabel(r.preview_date);
    if (r.joined === data.as_of) return ['Joined today', 'Salary preview tomorrow'];
    if (r.joined > data.as_of)
      return [
        'Upcoming joining',
        r.joined === r.preview_date
          ? 'Joins ' + next + ' · Preview same day'
          : 'Joins ' + dayLabel(r.joined) + ' · Preview from ' + next,
      ];
    return [
      r.preview_from === data.as_of ? 'Month starts today' : 'Upcoming month',
      'Salary preview from ' + next,
    ];
  }
  function timingInfo(r) {
    const t = timing(r);
    return t ? `<div class="pc-timing">${badge(t[0], 'pc-blue')}<small>${esc(t[1])}</small></div>` : '';
  }
  function guidance() {
    const group = rows(),
      auto = pending(group, 'Attendance'),
      salary = pending(group, 'Salary'),
      count = group.filter(eligible).length;
    const issues = group.filter(
      (r) => !r.batch && (r.required.length || r.errors.length || r.warnings.length)
    );
    find('.pc-overview').html(totals(group));
    const active = Object.values(filters).filter(Boolean).length;
    find('.pc-toggle').text('Filters' + (active ? ' (' + active + ')' : ''));
    find('.pc-summary').html(`<div class="pc-bulkbar">
      ${count ? button('Select all eligible (' + count + ')', 'eligible', true) : ''}
      ${issues.length ? button('Next issue (' + issues.length + ')', 'next') : ''}
      ${auto.length ? button('Review absences (' + auto.length + ')', 'absences') : ''}
      ${salary.length ? button('Review pay changes (' + salary.length + ')', 'variance') : ''}
      ${data.inline_corrections && hr && group.some(canCorrect) ? button('Bulk attendance', 'bulk') : ''}
      <span class="pc-count" aria-live="polite">${group.length} shown · ${
      group.filter((r) => r.expected).length
    } estimates</span>
    </div>`);
  }
  function status(r) {
    if (r.batch) return 'In batch';
    return r.result;
  }
  function eligible(r) {
    return !r.preview_from && !r.batch && !r.required.length && ['Ready', 'Review'].includes(r.result);
  }
  function rows() {
    return data.rows.filter(
      (r) =>
        matches(r) &&
        (!filter || filter === status(r)) &&
        [r.employee_name, r.employee, r.department].join(' ').toLowerCase().includes(query.toLowerCase())
    );
  }
  // Keep all payroll actions unavailable until every page has passed the roster check.
  async function loadPreview(period, id) {
    const plan = await call('preview_plan', { month: period });
    if (id !== revision) return;
    const results = new Map();
    const parts = [];
    const total = plan.rows.length;
    const panel = find('.pc-main').html(`
      <section class="pc-panel pc-loading">
        <div class="pc-row"><strong>Checking payroll</strong>
          <input type="search" aria-label="Find employee" placeholder="Find employee" value="${esc(query)}">
        </div>
        <progress aria-label="Payroll checks" max="${total || 1}" value="0"></progress>
        <div class="pc-row"><span role="status" class="pc-progress"></span>
          <small>Selection opens after all checks finish.</small></div>
        <div class="pc-table"></div>
      </section>`);
    find('.pc-company').text(plan.company);
    find('.pc-message').empty();
    function showPending() {
      const matched = plan.rows.filter((r) => [r.employee_name, r.employee, r.department]
        .join(' ').toLowerCase().includes(query.toLowerCase()));
      panel.find('progress').val(results.size);
      panel.find('.pc-progress').text(`${results.size} of ${total} checked ? Showing ${Math.min(30, matched.length)} of ${matched.length}`);
      panel.find('.pc-table').html(table(['Employee', 'Department', 'Preliminary check'],
        matched.slice(0, 30).map(r => {
          const checked = results.get(r.employee);
          const status = checked ? (checked.errors[0] || checked.warnings[0] || 'Checked')
            : r.state === 'Excluded' ? 'Outside payroll period' : 'Checking?';
          return [esc(r.employee_name) + '<small>' + esc(r.employee) + '</small>',
            esc(r.department || '?'), esc(status)];
        })));
    }
    panel.find('input').on('input', function (event) {
      event.stopPropagation();
      query = this.value;
      showPending();
    });
    showPending();
    let cursor = 0;
    let failed = false;
    async function loadPage() {
      while (!failed && id === revision && cursor < plan.offsets.length) {
        const index = cursor++;
        const offset = plan.offsets[index];
        const part = await call('overview', { month: period, offset, roster_token: plan.roster_token });
        if (failed || id !== revision) return;
        if (part.roster_token !== plan.roster_token || part.total !== total ||
            (part.next_offset ?? total) !== (plan.offsets[index + 1] ?? total) ||
            part.rows.length !== (plan.offsets[index + 1] ?? total) - offset ||
            part.rows.some((r, i) => r.employee !== plan.rows[offset + i].employee)) {
          throw new Error('Payroll roster changed');
        }
        parts[index] = part;
        for (const row of part.rows) results.set(row.employee, row);
        showPending();
      }
    }
    try {
      await Promise.all([loadPage(), loadPage()]);
    } catch (error) {
      failed = true;
      throw error;
    }
    if (id !== revision) return;
    if (results.size !== total) throw new Error('Incomplete payroll roster');
    const info = parts[0];
    info.rows = parts.flatMap(part => part.rows);
    info.issues = [...new Set(parts.flatMap(part => part.issues))];
    info.next_offset = null;
    return info;
  }
  async function refresh() {
    const id = ++revision;
    data = batch = null;
    selected.clear();
    find('.pc-main, .pc-caption').empty();
    find('.pc-message').text(month() ? 'Checking attendance, salary setup and slips…' : 'Choose a month.');
    if (!month()) return;
    try {
      const period = month();
      const info = await loadPreview(period, id);
      if (id !== revision) return;
      const shared = new Set(info.shared || []);
      for (const row of info.rows) {
        if (shared.has(row.employee) && row.bank === 'Valid format') {
          if (!row.warnings.some((x) => x.startsWith('Shared bank account'))) {
            row.warnings.push('Shared bank account. Verify the beneficiaries before paying.');
          }
          if (['Ready', 'Upcoming'].includes(row.result)) row.result = 'Review';
        }
      }
      data = info;
      hr = info.can_review_attendance;
      find('.pc-message').empty();
      find('.pc-company').text(data.company);
      find('.pc-caption').text(
        data.through < data.month + '-01'
          ? data.as_of < data.month + '-01'
            ? 'Upcoming payroll month'
            : 'First day of the month'
          : (data.complete
              ? 'Completed month'
              : data.last_day
              ? 'Last day · draft calculation available'
              : 'Preview') +
              ' · Through ' +
              dayLabel(data.through)
      );
      render();
    } catch (e) {
      if (id === revision) {
        data = null;
        find('.pc-main').empty();
        find('.pc-message').text('Checks did not finish. Refresh to reload all employees before running payroll.');
      }
    }
  }
  function render() {
    if (!data) return;
    if (batch) return renderBatch();
    const cards = ['', 'Ready', 'Review', 'Blocked', 'In batch'];
    if (data.rows.some((r) => status(r) === 'Upcoming')) cards.push('Upcoming');
    if (data.rows.some((r) => status(r) === 'Excluded')) cards.push('Excluded');
    const total = (k) => data.rows.filter((r) => !k || status(r) === k).length;
    const info =
      data.through < data.month + '-01'
        ? 'Salary previews start after the first day of employment in this month. You can check employee setup now.'
        : data.complete
        ? 'Verify all flagged items before closing attendance.'
        : data.last_day
        ? 'Last day of the month. Check punches and approvals before closing attendance.'
        : 'Earned pay covers completed days. Projected pay assumes attendance on remaining workdays and includes approved leave.';
    if (!cards.includes(filter)) filter = '';
    const roster = view !== 'Batches';
    const nav = cards
      .map(
        (k) =>
          `<button data-filter="${k}" aria-pressed="${filter === k}">${k || 'All'} <strong>${total(
            k
          )}</strong></button>`
      )
      .join('');
    find('.pc-main').html(`
      ${roster ? '<div class="pc-overview"></div>' : ''}
      ${
        data.together || data.issues.length || data.last_day
          ? `<div class="pc-notice">${data.last_day ? info : ''} ${
              data.together ? 'All eligible employees must run together.' : ''
            }${list(data.issues)}</div>`
          : ''
      }
        ${
          data.alerts.length
            ? `<div class="pc-warning"><strong>Several people were marked absent on the same day</strong> · Verify punches, holidays and device sync before closing.
        ${list(
          data.alerts.map(
            (a) =>
              a.day +
              ' · ' +
              a.count +
              ' of ' +
              a.total +
              ' recorded working-day employees marked absent automatically'
          )
        )}
        ${link('Check holidays', '/app/holiday-list')}${link('Device logs', '/app/employee-checkin')}</div>`
            : ''
        }
        <div class="pc-panel pc-roster">
          <div class="pc-nav">
            <div class="pc-views">${['Employees', 'Attendance', 'Comparison', 'Batches']
              .map(
                (t) =>
                  `<button class="pc-tab" data-view="${t}" aria-pressed="${t === view}">${
                    { Comparison: 'Salary', Batches: 'Batches' }[t] || t
                  }</button>`
              )
              .join('')}</div>
            ${
              roster
                ? `<div class="pc-search"><input type="search" placeholder="Find employee" aria-label="Find employee" value="${esc(
                    query
                  )}">
            <button class="btn btn-default pc-toggle" aria-controls="pc-filters" aria-expanded="${filtersOpen}">Filters</button></div>`
                : ''
            }
          </div>
          ${roster ? `<div class="pc-cards">${nav}</div>${controls()}` : ''}
          <div class="pc-table" data-mode="${view}"></div><div class="pc-footer"></div>
        </div>
        ${roster ? `<div class="pc-explainer">${info}</div>` : ''}
        <div class="pc-group pc-bottom">${link('Reconciliation', '/app/payroll-readiness')}${link(
      'Attendance',
      '/app/attendance-range'
    )}${link('Monthly adjustments', '/app/additional-salary')}${link(
      'Payroll entries',
      '/app/payroll-entry'
    )}</div>`);
    draw();
  }
  function draw() {
    if (view === 'Batches') {
      find('.pc-table').html(
        table(
          ['Payroll entry', 'Status', 'Employees', 'Net pay', 'Action'],
          data.batches.map((b, i) => [
            esc(b.name),
            badge(b.status),
            b.employees?.length ?? 'Company',
            money(b.net),
            b.managed
              ? button('Open', 'batch', true, `data-i="${i}"`)
              : link('Open entry', '/app/payroll-entry/' + safeId(b.name)),
          ])
        )
      );
      return;
    }
    guidance();
    const visible = rows();
    const onlyUpcoming = visible.length > 0 && visible.every((r) => status(r) === 'Upcoming');
    const heads = onlyUpcoming
      ? ['Employee', 'Status', 'Next step']
      : view === 'Attendance'
      ? ['Employee', 'Present', 'Absent', 'Half day', 'Auto absent', 'Missing', 'Attendance']
      : view === 'Comparison'
      ? ['Employee', 'Previous net', 'Expected net', 'Change', 'Explanation']
      : [
          'Employee',
          'Status',
          data.complete || data.last_day ? 'Gross' : 'Earned gross',
          'Deductions',
          data.complete || data.last_day ? 'Expected net' : 'Net to date',
          'Next step',
        ];
    const items = visible.map((r) => {
      const id = safeId(r.employee),
        c = r.counts || {},
        v = r.comparison || {},
        k = status(r);
      const who = `<div class="pc-group">${
        eligible(r)
          ? `<input type="checkbox" data-select="${id}" aria-label="Select ${esc(r.employee)}" ${
              selected.has(r.employee) ? 'checked' : ''
            }>`
          : ''
      }
                <div><button class="pc-person" data-person="${id}">${esc(
        r.employee_name
      )}</button><small>${esc(r.employee)}</small>${
        hr && (!r.preview_from || r.joined === data.as_of)
          ? `<button class="pc-person" data-calendar="${id}">${
              r.missing.length
                ? 'Fix missing dates'
                : r.proofs?.Attendance
                ? 'Review ' + r.auto_dates.length + (r.auto_dates.length === 1 ? ' absence' : ' absences')
                : 'Calendar'
            }</button>`
          : ''
      }${k === 'Upcoming' ? '' : timingInfo(r)}</div></div>`;
      if (onlyUpcoming) return [who, badge(timing(r)[0], 'pc-blue'), esc(timing(r)[1])];
      if (k === 'Upcoming') {
        if (view === 'Attendance') return [who, '—', '—', '—', '—', '—', timingInfo(r)];
        if (view === 'Comparison') return [who, money(v.previous), '—', '—', timingInfo(r)];
        return [
          who,
          badge(timing(r)[0], 'pc-blue'),
          '—',
          '—',
          '—',
          `<div class="pc-when">${esc(timing(r)[1])}</div>`,
        ];
      }
      if (view === 'Attendance')
        return [
          who,
          c.Present || 0,
          c.Absent || 0,
          c['Half Day'] || 0,
          r.auto_dates.length,
          r.dates_checked ? r.missing.length : '—',
          badge(r.closed ? 'Closed' : 'Open'),
        ];
      if (view === 'Comparison')
        return [
          who,
          money(v.previous),
          money((r.projected || r.expected)?.net_pay),
          v.delta == null
            ? '—'
            : badge(
                money(v.delta) + (v.percent == null ? '' : ' (' + v.percent + '%)'),
                v.review ? 'amber' : ''
              ),
          esc(v.reasons?.join(' · ') || (v.previous == null ? 'No comparable submitted slip' : 'No change')),
        ];
      return [
        who,
        badge(
          r.required.length && k !== 'Blocked'
            ? 'Confirm ' + r.required.join(' & ')
            : r.payment_hold && k === 'Review'
            ? 'Payment hold'
            : k,
          { Ready: 'green', Blocked: 'red', Review: 'amber' }[k]
        ),
        money(r.expected?.gross_pay) +
          (r.projected ? `<small>Projected ${money(r.projected.gross_pay)}</small>` : ''),
        money(r.expected?.total_deduction),
        money(r.expected?.net_pay) +
          (r.projected ? `<small>Projected ${money(r.projected.net_pay)}</small>` : ''),
        `<div class="pc-action">${
          r.errors.length || r.warnings.length ? `<small>${esc(r.errors[0] || r.warnings[0])}</small>` : ''
        }<button class="pc-person" data-person="${id}">${
          r.errors.length
            ? 'Review issues'
            : r.payment_hold
            ? 'Payment details'
            : r.warnings.length
            ? 'Review details'
            : 'View salary'
        }</button></div>`,
      ];
    });
    find('.pc-table').toggleClass('pc-waiting', onlyUpcoming).html(table(heads, items));
    if (view === 'Employees' && !onlyUpcoming) {
      find('.pc-table tbody tr').each((index, tr) => {
        tr.classList.toggle('pc-no-pay', !visible[index].expected);
      });
    }
    if (!items.length) {
      find('.pc-table .pc-empty').append(button('Clear filters', 'reset'));
      find('.pc-footer').empty();
      return;
    }
    if (onlyUpcoming) {
      find('.pc-footer').empty();
      find('.pc-summary').html(
        '<div class="pc-tools pc-count">No action needed. Salary previews start on the dates below.</div>'
      );
      return;
    }
    footer();
  }
  function footer() {
    const sum = data.rows
      .filter((r) => selected.has(r.employee))
      .reduce((v, r) => v + (r.expected?.net_pay || 0), 0);
    find('.pc-footer').toggleClass('pc-selected', !!selected.size);
    find('.pc-footer').html(`<div class="pc-row pc-tools"><div class="pc-group">${button(
      'Ready only',
      'ready'
    )}${button('Clear', 'clear')}<strong aria-live="polite">${selected.size} selected · ${money(
      sum
    )}</strong></div>
        ${
          !data.complete && !data.last_day
            ? '<small class="pc-locked-note">Payroll opens at month-end</small>'
            : ''
        }
        ${button(
          view === 'Comparison' ? 'Continue to payroll' : 'Review attendance',
          'review',
          true,
          !selected.size || !(data.complete || data.last_day) ? 'disabled' : ''
        )}</div>`);
  }
  function popup(title, html) {
    const d = new frappe.ui.Dialog({
      title,
      size: 'extra-large',
      fields: [{ fieldname: 'body', fieldtype: 'HTML' }],
    });
    d.fields_dict.body.$wrapper.html(`<div class="pay-center pc-modal">${html}</div>`);
    d.$wrapper.on('click', '.pc-modal a', () => d.hide());
    d.show();
    return d;
  }
  let lastIssue;
  const note =
    '<label>Reason for this change or confirmation</label><textarea class="form-control pc-reason" maxlength="500"></textarea>';
  const who = (r) => esc(r.employee_name) + '<small>' + esc(r.employee) + '</small>';
  const pick = (i) => `<input type="checkbox" aria-label="Include row ${i + 1}" data-pick="${i}">`;
  const chosen = (d, group) =>
    d.$wrapper
      .find('[data-pick]:checked')
      .toArray()
      .map((el) => group[+el.dataset.pick]);
  const allBox = '<label><input type="checkbox" class="pc-all"> Select all listed</label>';
  function bindAll(d) {
    d.$wrapper
      .on('change', '.pc-all', function () {
        d.$wrapper.find('[data-pick]').prop('checked', this.checked);
      })
      .on('change', '[data-pick]', () =>
        d.$wrapper.find('.pc-all').prop('checked', !d.$wrapper.find('[data-pick]:not(:checked)').length)
      );
  }
  function saveAction(d, label, task) {
    const seq = revision;
    d.set_primary_action(label, async () => {
      if (seq !== revision) return d.hide();
      const btn = d.get_primary_btn().prop('disabled', true);
      try {
        await task(d.$wrapper.find('.pc-reason').val()?.trim());
      } finally {
        btn.prop('disabled', false);
      }
    });
  }
  function confirmRows(group, kind) {
    const people = pending(group, kind),
      days = kind === 'Attendance',
      mass = days && people.some((r) => r.mass_days.length);
    const d = popup(
      days ? 'Were these employees absent?' : 'Check pay changes',
      `<p>${
        days
          ? 'The system marked these dates absent. Check punches and approved leave. If any date is wrong, open Calendar first. Confirming keeps all listed days absent and may reduce pay.'
          : 'Compare last month with this month. Confirm only changes you can explain.'
      }</p>
      ${
        mass
          ? '<div class="pc-warning">Many employees were absent together. <label><input type="checkbox" class="pc-device"> I checked holidays and device sync.</label></div>'
          : ''
      }
      ${allBox}${table(
        [
          'Include',
          'Employee',
          days ? 'All automatic absences' : 'Previous → expected net',
          days ? 'Check dates' : 'Reason',
        ],
        people.map((r, i) => [
          pick(i),
          who(r),
          days
            ? r.auto_dates.map((day) => badge(day, r.mass_days.includes(day) ? 'red' : 'amber')).join(' ')
            : money(r.comparison.previous) + ' → ' + money((r.projected || r.expected)?.net_pay),
          days
            ? `<button class="pc-person" data-open="${i}">Calendar</button>`
            : esc(r.comparison.reasons?.join(', ')),
        ])
      )}${note}`
    );
    bindAll(d);
    d.$wrapper.on('click', '[data-open]', function () {
      d.hide();
      calendar(people[this.dataset.open]);
    });
    saveAction(d, days ? 'Keep selected absences' : 'Confirm selected changes', async (reason) => {
      const items = chosen(d, people);
      if (!items.length || !reason) return frappe.msgprint('Choose employees and enter a reason.');
      await rv('confirm', {
        month: month(),
        kind,
        versions: JSON.stringify(Object.fromEntries(items.map((r) => [r.employee, r.proofs[kind]]))),
        reason,
        checked: +d.$wrapper.find('.pc-device').is(':checked'),
      });
      d.hide();
      frappe.show_alert('Confirmed for ' + items.length + ' employees');
      await (batch ? openBatch(batch.name) : refresh());
    });
  }
  async function calendar(r) {
    const seq = revision,
      result = await rv('calendar', { employee: r.employee, month: month() });
    if (seq !== revision) return;
    const days = result.days,
      offset = (new Date(days[0].date + 'T00:00:00Z').getUTCDay() + 6) % 7;
    const time = (t) => (t ? String(t).split(' ').pop().slice(0, 5) : '—');
    const d = popup(
      'Attendance · ' + month(),
      `<h4>${who(r)}</h4>
      <p>${
        result.editable
          ? 'Select one or more days to correct.'
          : 'Read only · Corrections are off in Company Workflow Settings.'
      } Automatic absences are highlighted.</p>
      <div class="pc-calendar">${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
        .map((v) => '<strong>' + v + '</strong>')
        .join('')}
      ${days
        .map((x, i) => {
          const auto = x.status === 'Absent' && x.source === 'Automatic';
          return `<button type="button" ${
            !i ? 'style="grid-column-start:' + (offset + 1) + '"' : ''
          } data-day="${i}" aria-pressed="false" class="${
            auto ? 'pc-auto' : x.status === 'Missing' ? 'pc-gap' : ''
          }" ${!result.editable || x.blocked ? 'disabled' : ''}>
        <b>${i + 1}</b> ${esc(x.status)}<small>${auto ? 'Automatic · ' : ''}${esc(
            x.blocked ||
              (x.first || x.last
                ? time(x.first) + ' – ' + time(x.last)
                : x.source === 'Automatic'
                ? 'No punches'
                : '')
          )}</small></button>`;
        })
        .join('')}</div><p class="pc-picked"></p>${
        pending([r], 'Attendance').length ? button('Check all automatic absences', 'keep') : ''
      }`
    );
    const selectedDays = () =>
      d.$wrapper
        .find('[data-day][aria-pressed=true]')
        .toArray()
        .map((el) => days[el.dataset.day]);
    d.$wrapper
      .on('click', '[data-day]', function () {
        this.setAttribute('aria-pressed', this.getAttribute('aria-pressed') !== 'true');
        d.$wrapper.find('.pc-picked').text(
          selectedDays()
            .map((x) => x.date)
            .join(', ')
        );
      })
      .on('click', '[data-pc=keep]', () => {
        d.hide();
        confirmRows([r], 'Attendance');
      });
    if (result.editable)
      saveAction(d, 'Correct selected days', () => {
        const items = selectedDays().map((x) => ({
          employee: r.employee,
          date: x.date,
          modified: x.modified,
        }));
        if (!items.length) return frappe.msgprint('Select at least one unlocked date.');
        d.hide();
        correct(items);
      });
  }
  function canCorrect(r) {
    return !r.closed && !r.batch && r.state !== 'Excluded' && !r.preview_from;
  }
  function bulk() {
    const people = rows().filter(canCorrect);
    const d = popup(
      'Correct attendance for one date',
      `<label>Attendance date <input type="date" min="${month()}-01" max="${
        data.through
      }" class="pc-date"></label> ${allBox}${table(
        ['Include', 'Employee'],
        people.map((r, i) => [pick(i), who(r)])
      )}`
    );
    bindAll(d);
    saveAction(d, 'Choose correction', () => {
      const date = d.$wrapper.find('.pc-date').val(),
        items = chosen(d, people).map((r) => ({ employee: r.employee, date }));
      if (!date || !items.length) return frappe.msgprint('Select a date and employees.');
      d.hide();
      correct(items);
    });
  }
  function correct(items) {
    const d = popup(
      'Correct attendance',
      `<p>${items.length} entries · Preview changes before saving. Payroll will be checked again.</p>
    <label>Action <select class="pc-status"><option value="">Choose…</option>${options([
      'Present',
      'Half Day',
      'Absent',
      'Calculate from times',
      'Leave',
    ])}</select></label>
    <div class="pc-times pc-group"><label>In <input type="time" class="pc-in"></label><label>Out <input type="time" class="pc-out"></label>
    <label>Break (min) <input type="number" min="0" value="0" class="pc-break"></label><label><input type="checkbox" class="pc-night"> Next day checkout</label></div>
    <div class="pc-leave"></div>${note}`
    );
    const field = (q) => d.$wrapper.find('.pc-' + q);
    field('status').on('change', async function () {
      const leave = this.value === 'Leave';
      field('times').toggle(!leave && this.value !== 'Absent');
      field('leave').empty();
      if (!leave) return;
      const opts = (await frappe.call({ method: 'sr_hrms.api.absence.options' })).message;
      const choices = (list, key) =>
        list.map((v) => `<option value="${esc(v.name)}">${esc(v[key])}</option>`).join('');
      const cats = opts.categories.filter((v) => v.behavior === 'Leave');
      if (!cats.length || !opts.leave_types.length)
        return field('leave').text(
          'Enable a Leave category in Absence Settings and an active Leave Type first.'
        );
      field('leave').html(
        `<p>One request per day. Leave requires approval.</p><select aria-label="Category" class="pc-category"><option value="">Category</option>${choices(
          cats,
          'label'
        )}</select> <select aria-label="Leave type" class="pc-type"><option value="">Leave type</option>${choices(
          opts.leave_types,
          'leave_type_name'
        )}</select>`
      );
      if (new Set(items.map((x) => x.employee)).size === 1) {
        const profile = (
          await frappe.call({
            method: 'sr_hrms.services.employee_360.profile',
            args: { employee: items[0].employee, month: month() },
          })
        ).message;
        field('leave').append(
          list((profile.balances || []).map((v) => v.leave_type + ' · ' + v.balance_leaves + ' available'))
        );
      }
    });
    saveAction(d, 'Preview changes', async (reason) => {
      const status = field('status').val(),
        times = !['Leave', 'Absent'].includes(status);
      if (!status || !reason) return frappe.msgprint('Choose an action and enter a reason.');
      if (status === 'Leave' && (!field('category').val() || !field('type').val()))
        return frappe.msgprint('Choose a leave category and leave type first.');
      const changes = items.map((item) => ({
        ...item,
        status,
        ...(times
          ? {
              first: field('in').val(),
              last: field('out').val(),
              overnight: +field('night').is(':checked'),
              break_minutes: Number(field('break').val()),
            }
          : status === 'Leave'
          ? { category: field('category').val(), leave_type: field('type').val() }
          : {}),
      }));
      const args = { month: month(), changes: JSON.stringify(changes), reason },
        seq = revision;
      const preview = await rv('correct', args);
      if (seq !== revision) return;
      d.hide();
      const check = popup(
        'Review attendance changes',
        `${table(
          ['Employee', 'Date', 'Current', 'Proposed'],
          preview.rows.map((x) => [esc(x.employee), esc(x.date), esc(x.old), esc(x.new)])
        )}<p>${esc(reason)}</p>${
          preview.rows.some((row) => row.new === 'Absent') && items.length > 1
            ? '<label><input class="pc-verify" type="checkbox"> I checked holidays, leave and device logs before marking absences.</label>'
            : ''
        }`
      );
      saveAction(check, status === 'Leave' ? 'Request leave' : 'Save changes', async () => {
        const result = await rv('correct', {
          ...args,
          token: preview.token,
          checked: +check.$wrapper.find('.pc-verify').is(':checked'),
        });
        check.hide();
        frappe.show_alert(result.saved + ' entries saved');
        await refresh();
      });
    });
  }
  const payable = (r) =>
    r.actual &&
    !r.payment_hold &&
    ['Pending', 'Part paid', 'Processing', 'File generated'].includes(r.payment) &&
    r.actual.net_pay > r.received;
  function payments() {
    const b = batch,
      people = b.rows.filter(payable);
    const d = popup(
      'Record confirmed transfers',
      `<p>Record full or partial payments already made. No funds will be sent.</p>${allBox}${table(
        ['Include', 'Employee', 'Outstanding', 'Amount paid', 'Reference'],
        people.map((r, i) => {
          const due = (r.actual.net_pay - r.received).toFixed(2);
          return [
            pick(i),
            who(r),
            money(due),
            `<input type="number" min="0.01" max="${due}" step="0.01" aria-label="Amount" value="${due}">`,
            '<input type="text" maxlength="500" aria-label="Transfer reference">',
          ];
        })
      )}`
    );
    bindAll(d);
    saveAction(d, 'Record payments', async () => {
      const entries = d.$wrapper
        .find('[data-pick]:checked')
        .toArray()
        .map((el) => {
          const tr = $(el).closest('tr');
          return {
            employee: people[el.dataset.pick].employee,
            amount: tr.find('[type=number]').val(),
            reference: tr.find('[type=text]').val().trim(),
          };
        });
      if (!entries.length || entries.some((x) => !x.reference))
        return frappe.msgprint('Choose transfers and provide each reference.');
      await call('action', {
        name: b.name,
        token: b.token,
        step: 'payments',
        employee: JSON.stringify(entries),
      });
      d.hide();
      await openBatch(b.name);
    });
  }
  function issueLinks(r) {
    const issues = [...r.errors, ...r.warnings].join(' ');
    const options = [
      [/salary assignment|salary structure|increment/i, 'Review salary', 'salary-structure-assignment'],
      [/leave application/i, 'Review leave', 'leave-application'],
      [/overtime/i, 'Review OT', 'overtime-approval'],
      [/payroll profile|PF|ESIC|UAN/i, 'Review payroll profile', 'employee-payroll-profile'],
      [/last working|exit/i, 'Review settlement', 'employee-separation'],
      [/attendance regularization/i, 'Review correction', 'attendance-regularization'],
    ];
    return options
      .filter(([pattern]) => pattern.test(issues))
      .map(([, label, route]) => link(label, '/app/' + route + '?employee=' + safeId(r.employee)))
      .join('');
  }
  function payLines(r, kind, title, total) {
    const items = (r.breakdown || []).filter((x) => x.kind === kind);
    const rows = items.map((item) => {
      const label = esc(item.label);
      const explanation = item.explanation
        ? `<details><summary>${label}</summary><div>${esc(item.explanation)}</div></details>`
        : label;
      return `<tr><td>${explanation}</td><td>${money(item.amount)}</td></tr>`;
    });
    return `<section class="pd-lines"><div class="pd-between"><b>${title}</b><strong>${money(
      total
    )}</strong></div>
    ${
      items.length
        ? `<table aria-label="${title}"><tbody>${rows.join('')}</tbody></table>`
        : '<small>No components</small>'
    }</section>`;
  }

  function paySummary(r) {
    const info = r.expected;
    if (!info) return '';
    const partial = !data.complete && !data.last_day;
    const days = r.days || {};
    const values = [
      [partial ? 'Net to date' : 'Expected net', info.net_pay],
      [partial ? 'Earned gross' : 'Gross pay', info.gross_pay],
      ['Deductions', info.total_deduction],
      ...(r.projected ? [['Projected net', r.projected.net_pay]] : []),
    ];
    const attendance = [
      ['Payable', days.payable_days],
      ['Unpaid', days.unpaid_days],
      ['Absent', days.absent_days],
      ['Paid leave', days.paid_leave_days],
      ['Pending', r.pending_days],
    ];
    return `<div class="pd-summary">${values
      .map(([k, v]) => `<div><small>${k}</small><strong>${money(v)}</strong></div>`)
      .join('')}</div>
      ${
        r.projected
          ? `<div class="pd-caption">Monthly gross ${money(r.monthly_gross)} · Projected gross ${money(
              r.projected.gross_pay
            )} · Projection assumes attendance on remaining workdays and includes approved leave.</div>`
          : ''
      }
      <div class="pd-days"><b>Attendance days</b>${attendance
        .filter(([, v]) => v != null)
        .map(([k, v]) => `<span>${k} <b>${esc(v)}</b></span>`)
        .join('')}</div>
      <div class="pd-between pd-section"><strong>Salary breakdown</strong><small>Expand a component to see its calculation</small></div>
      <div class="pd-columns">${payLines(r, 'earnings', 'Earnings', info.gross_pay)}${payLines(
      r,
      'deductions',
      'Deductions',
      info.total_deduction
    )}</div>
      <div class="pd-cost"><span>Employer contributions <b>${money(
        info.employer_contribution_total
      )}</b></span>
      <span>${partial ? 'CTC to date' : 'CTC'} <b>${money(info.total_ctc)}</b></span></div>`;
  }

  async function person(r) {
    const seq = revision;
    const period = new Date(month() + '-01T00:00:00Z').toLocaleDateString('en-GB', {
      month: 'short',
      year: 'numeric',
      timeZone: 'UTC',
    });
    const upcoming = timing(r);
    const blocked = r.errors.length > 0;
    const hold = Boolean(r.payment_hold && (r.bank_issues?.length || r.expected));
    const needsReview = r.warnings.length || r.required.length;
    const statusLabel = blocked
      ? 'Blocked'
      : hold
      ? 'Payment hold'
      : needsReview
      ? 'Needs review'
      : upcoming
      ? upcoming[0]
      : r.result;
    const tone = blocked
      ? 'red'
      : hold || needsReview
      ? 'amber'
      : upcoming
      ? 'pc-blue'
      : r.result === 'Ready'
      ? 'green'
      : '';
    const profile = link('Employee 360°', '/app/employee-360/' + safeId(r.employee));
    const bank = link(hold ? 'Check bank details' : 'Bank details', '/app/employee/' + safeId(r.employee));
    const dates = (label, items) =>
      items.length
        ? `<div class="pd-dates"><b>${label}</b> ${items
            .map((day) => `<time datetime="${esc(day)}" title="${esc(day)}">${esc(dayLabel(day))}</time>`)
            .join(' ')}</div>`
        : '';
    const messages = [...r.errors, ...r.warnings]
      .filter((m) => !r.missing.length || !/^\d+ working day\(s\) without attendance$/.test(m))
      .map((m) =>
        m
          .replace(/^Payment hold · /, '')
          .replace(/^Confirm (\d+) automatic absence\(s\)$/, 'Check the automatic absence dates below.')
      );
    const showIssue = blocked || needsReview || hold || r.missing.length;
    const checkAttendance = r.missing.length || r.proofs?.Attendance;
    const html = `<div class="pd-body">
      <div class="pd-between pd-identity"><div><h4>${esc(r.employee_name)}</h4><small>${[
      r.employee,
      r.designation,
      r.department,
    ]
      .filter(Boolean)
      .map(esc)
      .join(' · ')}</small></div>
      ${badge(statusLabel, tone)}</div>
      ${upcoming ? `<div class="pd-timing">${esc(upcoming[1])}</div>` : ''}
      ${
        showIssue
          ? `<section class="pd-alert ${blocked ? 'pd-block' : ''}"><b>${
              blocked ? 'Resolve before payroll' : hold ? 'Payment is on hold' : 'Check before payroll'
            }</b>
        ${list([...new Set(messages)])}
        ${dates('Missing attendance', r.missing)}
        ${
          r.missing.length
            ? '<div>Check these dates in the attendance calendar before calculating pay.</div>'
            : ''
        }
        ${r.proofs?.Attendance ? dates('Marked absent automatically', r.auto_dates) : ''}
        <div class="pd-actions pd-fix">${hold ? bank : ''}${issueLinks(r)}</div></section>`
          : ''
      }
      ${paySummary(r)}
      ${
        r.comparison?.reasons?.length
          ? `<details class="pd-more"><summary>Changes from last month</summary>${list(
              r.comparison.reasons
            )}</details>`
          : ''
      }
      ${
        r.confirmed.length
          ? `<details class="pd-more"><summary>Review history (${r.confirmed.length})</summary>
        ${list(r.confirmed.map((v) => v.kind + ' checked by ' + v.by + ' · ' + v.at))}${dates(
              'Automatic absences',
              r.auto_dates
            )}</details>`
          : ''
      }
      <div class="pd-actions pd-links">${profile}${hold ? '' : bank}${
      !r.preview_from
        ? link('Attendance register', '/app/attendance-range?attendance_date=' + month() + '-01')
        : ''
    }</div>
      <details class="pd-more pd-assign" hidden><summary>Employee setup</summary><div class="pd-actions pc-fixes"></div></details>
    </div>`;
    const d = popup(__('Payroll') + ' · ' + period, html);
    d.$wrapper.addClass('pc-person-dialog');
    const bar = d.$wrapper.find('.pd-fix');
    const links = d.$wrapper.find('.pd-links');
    if (hr && (!r.preview_from || r.joined === data.as_of))
      $('<button class="btn btn-default">Attendance calendar</button>')
        .prependTo(checkAttendance && bar.length ? bar : links)
        .on('click', () => {
          d.hide();
          calendar(r);
        });
    for (const kind of ['Attendance', 'Salary'])
      if (pending([r], kind).length)
        $('<button class="btn btn-primary">')
          .text('Review ' + kind.toLowerCase())
          .prependTo(bar.length ? bar : links)
          .on('click', () => {
            d.hide();
            confirmRows([r], kind);
          });
    if (
      !batch &&
      (r.result === 'Blocked' || r.result === 'Review') &&
      (frappe.session.user === 'Administrator' ||
        ['HR HRO', 'Admin HRO'].some((role) => frappe.user.has_role(role)))
    ) {
      const snapshot = (
        await frappe.call({
          method: 'sr_hrms.services.employee_360.profile',
          args: { employee: r.employee, month: month() },
        })
      ).message;
      if (seq !== revision) return;
      const fixes = d.$wrapper.find('.pc-fixes');
      snapshot.checks
        .filter((x) => x.can_assign)
        .forEach((x) => {
          const relevant =
            bar.length && messages.some((m) => m.toLowerCase().includes(x.label.toLowerCase()));
          if (!relevant) d.$wrapper.find('.pd-assign').prop('hidden', false);
          $('<button class="btn btn-default">')
            .text('Assign ' + x.label)
            .appendTo(relevant ? bar : fixes)
            .on('click', () => {
              d.hide();
              sr_hrms.assign_from_profile(
                snapshot,
                x,
                () => revision === seq && frappe.get_route()[0] === 'payroll-center',
                refresh
              );
            });
        });
    }
  }
  async function review() {
    const seq = revision,
      args = { month: month(), employees: JSON.stringify([...selected]) };
    const r = await call('review', args);
    if (seq !== revision) return;
    const closed = r.status === 'Closed',
      waiting = r.status === 'Processing' && !r.retryable;
    const names = data.rows.filter((v) => selected.has(v.employee)).map((v) => v.employee_name);
    const d = popup(
      __('Verify attendance'),
      `${stage(1)}<h4>${selected.size} ${selected.size === 1 ? 'employee' : 'employees'} · ${esc(
        r.status
      )}</h4><p>${names.map(esc).join(', ')}</p>
          ${totals(data.rows.filter((v) => selected.has(v.employee)))}${list(r.issues)}${list(r.warnings)}
          <p>${
            waiting
              ? 'Attendance is processing. Refresh review to check progress.'
              : closed
              ? data.last_day
                ? 'Calculate a draft using closed attendance. Leave settlement and submission open after month-end.'
                : 'Calculate salary days and settle applicable leave for this completed month. No slips will be submitted.'
              : 'Closing attendance processes these employees and locks their dates. Check exceptions first.'
          }</p>
          <textarea class="form-control pc-reason" maxlength="500" placeholder="Review note for flagged items"></textarea>`
    );
    if (r.issues.length) return;
    d.set_primary_action(
      waiting
        ? 'Refresh review'
        : closed
        ? 'Calculate salary'
        : r.retryable
        ? 'Retry processing'
        : 'Confirm and close',
      async () => {
        if (seq !== revision) return d.hide();
        if (waiting) {
          d.hide();
          return review();
        }
        const reason = d.$wrapper.find('.pc-reason').val().trim();
        if (r.warnings.length && !reason) return frappe.msgprint(__('Add a review note for flagged items.'));
        d.get_primary_btn().prop('disabled', true);
        try {
          const result = await call('proceed', {
            ...args,
            token: r.token,
            action: closed ? 'calculate' : 'close',
            reason,
          });
          d.hide();
          if (result.name) await openBatch(result.name);
          else await review();
        } finally {
          d.get_primary_btn().prop('disabled', false);
        }
      }
    );
  }
  async function openBatch(name) {
    const seq = ++revision;
    const result = await call('detail', { name });
    if (seq !== revision) return;
    batch = result;
    renderBatch();
  }
  const transitions = {
    Pending: ['On hold', 'Processing', 'Paid'],
    'On hold': ['Pending'],
    Processing: ['Failed', 'Paid'],
    Failed: ['Processing', 'On hold', 'Pending'],
    'File generated': ['Processing', 'Paid', 'Failed'],
  };
  function renderBatch() {
    const b = batch,
      s = b.status,
      submitted = s === 'Submitted',
      locked = s === 'Paid/Locked';
    const actions = [],
      enable = !b.issues.length && !b.stale;
    const next = (title, step, allowed = true) =>
      actions.push(button(title, step, true, enable && allowed ? '' : 'disabled'));
    if (s === 'Calculated') {
      if (b.next_approver)
        next(
          'Approve salary',
          'approve',
          frappe.session.user === b.next_approver && b.maker !== frappe.session.user
        );
      else next('Generate draft slips', 'generate');
    }
    if (s === 'Generated' && b.checker) next('Review slips', 'reviewSlips');
    if (s === 'Reviewed') next('Approve slips', 'authorize');
    if (s === 'Approved' || (s === 'Generated' && !b.checker)) next('Submit payroll', 'submit', b.can_submit);
    if (submitted) {
      if (
        b.rows.some(
          (r) =>
            r.payment === 'Pending' && !r.payment_hold && ['Bank', 'Bank Transfer'].includes(r.payment_mode)
        )
      )
        actions.push(button('Bank CSV', 'bank'));
      next(
        'Lock payroll',
        'lock',
        b.rows.every((r) => r.payment === 'Paid' && !r.payment_hold)
      );
      if (b.rows.some(payable)) next('Record payments', 'payments');
      if (!b.rows.some((r) => ['Processing', 'Paid', 'File generated', 'Part paid'].includes(r.payment)))
        actions.push(button('Reverse and replace', 'reverse'));
    }
    if (['Calculated', 'Generated', 'Reviewed', 'Approved'].includes(s))
      actions.push(button('Recalculate', 'correct'));
    if (submitted || locked)
      actions.push(
        link(
          'Salary register',
          '/api/method/sr_hrms.services.salary_export.download_salary_excel?payroll_entry=' + safeId(b.name)
        ),
        button('PF / ESIC / TDS CSV', 'stat')
      );
    if (locked) actions.push(link('Future adjustment', '/app/additional-salary'));
    const net = b.rows.every((r) => r.actual || r.expected)
      ? b.rows.reduce((sum, r) => sum + (r.actual || r.expected).net_pay, 0)
      : null;
    find('.pc-main').html(`${stage(submitted || locked ? 4 : s === 'Calculated' ? 2 : 3)}
            <div class="pc-row"><div class="pc-group">${button('All batches', 'back')}<strong>${esc(
      b.name
    )}</strong>${badge(s, locked ? 'green' : '')}</div><h4>${money(net)} net</h4></div>
            ${
              b.can_submit
                ? ''
                : '<div class="pc-warning">Last-day draft. Submit after month-end.' +
                  (b.pending_settlement ? ' Recalculate for leave settlement first.' : '') +
                  '</div>'
            }
            <div class="pc-notice">Prepared by ${esc(b.maker)} ${
      b.next_approver ? ' · Waiting for ' + esc(b.next_approver) : ''
    }
            ${b.approvals.length ? ' · Approved by ' + b.approvals.map(esc).join(', ') : ''}
            ${
              submitted
                ? ' · Record confirmed transfers only. This screen does not send funds.'
                : locked
                ? ' · Use Additional Salary in an open period for adjustments.'
                : ''
            }</div>
            ${
              b.stale || b.issues.length
                ? `<div class="pc-warning">${
                    b.stale ? 'Inputs changed. Check the figures and obtain fresh approvals.' : ''
                  }${list(b.issues)}</div>`
                : ''
            }
            <div class="pc-panel">${table(
              ['Employee', 'Gross', 'Deductions', 'Net pay', 'Slip', 'Payment'],
              b.rows.map((r, i) => {
                const val = r.actual || r.expected;
                const changes = (transitions[r.payment] || []).filter(
                  (v) => !r.payment_hold || ['Failed', 'On hold'].includes(v)
                );
                return [
                  `<button class="pc-person" data-person="${safeId(r.employee)}">${esc(
                    r.employee_name
                  )}</button><small>${esc(r.employee)}</small>${list(r.warnings)}`,
                  money(val?.gross_pay),
                  money(val?.total_deduction),
                  money(val?.net_pay),
                  r.slip
                    ? link(r.slip, '/app/salary-slip/' + safeId(r.slip)) +
                      (locked ? button('Adjust', 'adjust', false, `data-i="${i}"`) : '')
                    : 'Preview',
                  (r.bank_review ? button('Verify beneficiary', 'verify_bank', false, `data-i="${i}"`) : '') +
                    badge(
                      r.payment_hold ? 'On hold' : r.payment,
                      r.payment_hold ? 'amber' : r.payment === 'Paid' ? 'green' : ''
                    ) +
                    (r.received
                      ? `<small>Received ${money(r.received)} · Due ${money(
                          val.net_pay - r.received
                        )}</small>`
                      : '') +
                    (submitted && changes.length && enable
                      ? `<select aria-label="Update payment" data-payment="${i}"><option value="">Update…</option>${changes
                          .map((v) => `<option>${v}</option>`)
                          .join('')}</select>`
                      : ''),
                ];
              })
            )}<div class="pc-tools pc-group">${actions.join('')}</div></div>
            <details class="pc-bottom"><summary>Activity · ${b.events.length}</summary>${table(
      ['Time', 'Action', 'Employee', 'User', 'Note'],
      b.events
        .slice()
        .reverse()
        .map((e) => [
          esc(e.at),
          esc(e.action),
          esc(e.employee || e.employees?.join(', ')),
          esc(e.user),
          esc(e.reason),
        ])
    )}</details>`);
  }
  function download(blob, name) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  }
  function statutory() {
    const keys = [
      'pf_employee_contribution',
      'pf_employer_contribution',
      'esi_employee',
      'esi_employer',
      'tds_amount',
    ];
    const lines = [
      ['Employee', 'Name', 'Slip', ...keys],
      ...batch.rows
        .filter((r) => r.actual)
        .map((r) => [r.employee, r.employee_name, r.slip, ...keys.map((k) => r.actual[k])]),
    ];
    const quote = (v) =>
      '"' +
      String(v ?? '')
        .replace(/^\s*[=+@-]/, (s) => "'" + s)
        .replaceAll('"', '""') +
      '"';
    download(
      new Blob(['\ufeff' + lines.map((row) => row.map(quote).join(',')).join('\r\n')], { type: 'text/csv' }),
      batch.name + '-contributions.csv'
    );
  }
  async function bank() {
    const b = batch;
    const result = await fetch('/api/method/' + api + 'bank_file', {
      method: 'POST',
      headers: { 'X-Frappe-CSRF-Token': frappe.csrf_token },
      body: new URLSearchParams({ name: b.name, token: b.token }),
    });
    if (!result.ok || !result.headers.get('content-disposition'))
      return frappe.msgprint(
        __('Bank export unavailable. Refresh and check permission, eligibility and payment status.')
      );
    download(await result.blob(), b.name + '-bank.csv');
    if (batch === b) await openBatch(b.name);
  }
  function confirmStep(step, title, employee, target) {
    const b = batch,
      required =
        ['correct', 'reverse', 'payment', 'verify_bank'].includes(step) ||
        (step === 'generate' && b.rows.some((r) => r.warnings.length));
    const d = popup(
      __('Confirm payroll action'),
      `<h4>${esc(title)}</h4><p>${esc(b.name)} · ${
        employee ? esc(employee) : b.rows.length + ' employees'
      }</p>
            ${
              step === 'reverse'
                ? '<p>This reverses submitted slips and creates a replacement batch.</p>'
                : ''
            }
            ${
              step === 'lock'
                ? '<p>Locking is permanent. Record later adjustments in a future month.</p>'
                : ''
            }
            <label>Reason or payment reference ${
              required ? '(required)' : '(optional)'
            }</label><textarea class="form-control pc-reason" maxlength="500"></textarea>`
    );
    d.set_primary_action(__('Confirm'), async () => {
      if (batch !== b) return d.hide();
      const reason = d.$wrapper.find('.pc-reason').val().trim();
      if (required && !reason) return frappe.msgprint(__('Enter a reason or reference.'));
      d.get_primary_btn().prop('disabled', true);
      try {
        const result = await call('action', { name: b.name, token: b.token, step, reason, employee, target });
        d.hide();
        if (batch === b) await openBatch(result.name);
      } finally {
        d.get_primary_btn().prop('disabled', false);
      }
    });
  }
  root
    .on('change', 'input[type=month]', () => {
      filter = query = '';
      filters = {};
      filtersOpen = false;
      view = 'Employees';
      refresh();
    })
    .on('input', 'input[type=search]', function () {
      query = this.value;
      selected.clear();
      draw();
    })
    .on('click', '[data-view]', function () {
      view = this.dataset.view;
      render();
    })
    .on('click', '[data-filter]', function () {
      filter = this.dataset.filter;
      selected.clear();
      if (view === 'Batches') view = 'Employees';
      render();
    })
    .on('click', '.pc-toggle', function () {
      filtersOpen = !filtersOpen;
      this.setAttribute('aria-expanded', String(filtersOpen));
      find('.pc-filters').prop('hidden', !filtersOpen);
    })
    .on('change', '[data-field]', function () {
      filters[this.dataset.field] = this.value;
      selected.clear();
      draw();
    })
    .on('click', '[data-calendar]', function () {
      calendar(data.rows.find((r) => r.employee === decodeURIComponent(this.dataset.calendar)));
    })
    .on('change', '[data-select]', function () {
      const id = decodeURIComponent(this.dataset.select);
      if (this.checked) selected.add(id);
      else selected.delete(id);
      footer();
    })
    .on('click', '[data-person]', function () {
      person((batch || data).rows.find((r) => r.employee === decodeURIComponent(this.dataset.person)));
    })
    .on('change', '[data-payment]', function () {
      const target = this.value;
      this.value = '';
      if (target)
        confirmStep(
          'payment',
          'Record payment · ' + target,
          batch.rows[this.dataset.payment].employee,
          target
        );
    })
    .on('click', '[data-pc]', async function () {
      if (busy) return;
      busy = true;
      try {
        const k = this.dataset.pc;
        if (k === 'reset') {
          filter = query = '';
          filters = {};
          filtersOpen = false;
          selected.clear();
          return render();
        }
        if (k === 'absences' || k === 'variance')
          return confirmRows(rows(), k === 'absences' ? 'Attendance' : 'Salary');
        if (k === 'bulk') return bulk();
        if (k === 'payments') return payments();
        if (k === 'next') {
          const issues = rows().filter(
            (r) => !r.batch && (r.required.length || r.errors.length || r.warnings.length)
          );
          const r = issues[(issues.findIndex((r) => r.employee === lastIssue) + 1) % issues.length];
          if (r) {
            lastIssue = r.employee;
            return await person(r);
          }
          return;
        }
        if (k === 'refresh') return await (batch ? openBatch(batch.name) : refresh());
        if (k === 'back') {
          view = 'Batches';
          return await refresh();
        }
        if (k === 'verify_bank')
          return confirmStep(
            k,
            'Confirm beneficiary after independent bank review',
            batch.rows[this.dataset.i].employee
          );
        if (k === 'batch') return await openBatch(data.batches[this.dataset.i].name);
        if (k === 'review') return await review();
        if (k === 'clear' || k === 'ready' || k === 'eligible') {
          selected.clear();
          if (k === 'ready' || k === 'eligible')
            rows()
              .filter((r) => eligible(r) && (k === 'eligible' || status(r) === 'Ready'))
              .forEach((r) => selected.add(r.employee));
          return draw();
        }
        if (k === 'bank')
          return frappe.confirm(
            __(
              'Download pending bank transfers and mark them as file generated? This contains confidential bank details.'
            ),
            bank
          );
        if (k === 'stat') return statutory();
        if (k === 'adjust' && batch.status === 'Paid/Locked') {
          const r = batch.rows[this.dataset.i];
          const earliest = frappe.datetime.add_months(month() + '-01', 1);
          const today = frappe.datetime.get_today();
          return frappe.new_doc('Additional Salary', {
            employee: r.employee,
            company: data.company,
            payroll_date: today < earliest ? earliest : today,
            reference: r.slip,
            reason: 'Adjustment for ' + batch.name,
          });
        }
        confirmStep(k === 'reviewSlips' ? 'review' : k, this.textContent);
      } finally {
        busy = false;
      }
    });
  wrapper.refreshCenter = refresh;
};
frappe.pages['payroll-center'].on_page_show = (w) => w.refreshCenter();
