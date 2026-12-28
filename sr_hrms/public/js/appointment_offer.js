// The server owns all calculations. Keep the manual grid intact until HR accepts a quote.
window.appointmentOffer = function (d, letter, choices, api, setSalary, refresh, company) {
  const root = d.fields_dict.offer_panel.$wrapper;
  // Field dependencies can refresh grid visibility after d.set_value.
  d.fields_dict.salary_rows.$wrapper.addClass('al-offer-grid');
  root.addClass('ac-offer').html(`
    <div class="ac-mode" role="group" aria-label="Salary entry method">
      <button type="button" data-mode="Manual"><strong>Enter manually</strong><small>Type the salary and components</small></button>
      <button type="button" data-mode="Automatic"><strong>Use salary structure</strong><small>Calculate from agreed CTC</small></button>
    </div>
    <div data-disabled></div>
    <div class="offer-controls">
      <div class="ac-row ac-structure"><label>Salary structure<select class="form-control" name="structure"></select></label>
      <button type="button" class="btn btn-default" data-load>Check assignment</button></div>
      <div data-match role="status"></div>
      <div class="ac-row">
        <label>CTC period<select class="form-control" name="basis"><option>Monthly</option><option>Annual</option></select></label>
        <label>Agreed CTC<input class="form-control" name="amount" inputmode="decimal" placeholder="Enter amount"></label>
        <label>Provident fund<select class="form-control" name="pf"><option value="">Choose PF rule</option><option>Company rule</option><option>Not applicable</option></select></label>
        <label>ESIC coverage<select class="form-control" name="esi"><option value="">Confirm coverage</option><option>Yes</option><option>No</option></select></label>
      </div>
      <small data-basis></small>
      <button type="button" class="btn btn-primary" data-calc>Calculate &amp; preview</button>
      <div role="status" data-result></div>
    </div>
    <label data-reason>Reason for manual override<input class="form-control" maxlength="500"></label>`);
  const field = (name) => root.find('[name="' + name + '"]');
  const result = root.find('[data-result]');
  const match = root.find('[data-match]');
  let mode = 'Manual',
    candidate = null;
  const automatic = () => mode === 'Automatic';
  const get = (name) => d.get_value(name);
  let quote = letter?.offer,
    original = letter?.salary_breakup;
  let accepted,
    template,
    sequence = 0,
    override = false,
    initialized = false;
  const keys = ['structure', 'amount', 'basis', 'pf', 'esi'];
  const labelOptions = () => template?.offer_labels ? {label_template: template.name} : {};
  const inputs = () => ({
    ...Object.fromEntries(keys.map((k) => [k, field(k).val()])),
    ctc_split: Number(!!template?.offer_ctc_split),
    ...labelOptions(),
  });
  const context = () => ({ employee: get('employee'), day: get('joining_date') });
  const fingerprint = () => JSON.stringify([context(), get('template'), inputs()]);
  field('structure').append(new Option('Choose a structure', ''));
  choices.forEach((s) =>
    field('structure').append(new Option(s.structure_name + ' (' + s.currency + ')', s.name)),
  );
  if (quote) keys.forEach((k) => field(k).val(quote.inputs[k]));
  function display() {
    const auto = automatic();
    d.$wrapper.toggleClass('al-offer-active', auto);
    root
      .find('[data-mode]')
      .each((_, btn) => btn.setAttribute('aria-pressed', String(btn.dataset.mode === mode)));
    root
      .find('[data-basis]')
      .text(
        template?.offer_ctc_split
          ? 'Components split the full CTC. Employer shares are included once.'
          : 'Employer costs are included in CTC. Components split the remaining gross pay.',
      );
    if (auto && quote?.inputs?.source === 'assignment' && accepted === fingerprint()) {
      root.find('[data-basis]').text('Using the saved salary assignment, including employee and employer cost sharing.');
    }
    root.find('.offer-controls').toggle(auto);
    root.find('[data-reason]').toggle(!auto && override);
    for (const k of [
      'include_salary',
      'salary_rows',
      'salary_notes',
      'salary_currency',
      'salary_preset',
      'load_salary_preset',
      'salary_summary',
    ]) {
      d.fields_dict[k].$wrapper.toggle(!auto);
    }

    for (const k of ['monthly_ctc', 'annual_ctc', 'salary']) {
      if (d.fields_dict[k]) d.set_df_property(k, 'read_only', Number(auto));
    }
  }
  function render(salary, lines, imported = quote?.inputs?.source === 'assignment') {
    result.empty();
    const money = (v) =>
      Number(v).toLocaleString(salary.currency === 'INR' ? 'en-IN' : 'en-US', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      });
    const t = salary.totals;
    const totals = $('<div class="ac-totals">').appendTo(result);
    for (const [label, key] of [
      ['Monthly CTC', 'ctc'],
      ['Gross pay', 'gross'],
      [imported ? 'Estimated net pay' : 'Take-home before tax', 'net'],
    ]) {
      const block = $('<div>').appendTo(totals);
      $('<small>').text(label).appendTo(block);
      $('<strong>')
        .text((salary.currency === 'INR' ? '₹' : salary.currency + ' ') + money(t[key].monthly))
        .appendTo(block);
    }
    const pf = lines?.find((line) => line.pf_wages != null);
    if (pf)
      $('<p>')
        .text(
          'PF wage base · ' +
            money(pf.pf_wages) +
            (pf.pf_cap ? '   /   Limit per share · ' + money(pf.pf_cap) : ''),
        )
        .appendTo(result);
    const table = $(
      '<table><thead><tr><th>Component</th><th>Monthly</th><th>Annual</th></tr></thead><tbody></tbody></table>',
    )
      .appendTo(result)
      .find('tbody');
    function row(label, amounts, cls = '') {
      const tr = $('<tr>').addClass(cls).appendTo(table);
      const suffix = ' - ' + company;
      const name = label.endsWith(suffix) ? label.slice(0, -suffix.length) : label;
      $('<td>')
        .attr('title', label)
        .text(name.replace(/^(EPF|ESI)_(EMPLOYEE|EMPLOYER)\b/, '$1'))
        .appendTo(tr);
      for (const period of ['monthly', 'annual']) $('<td>').text(money(amounts[period])).appendTo(tr);
    }
    for (const group of ['Earnings', 'Employer contributions', 'Employee deductions']) {
      const rows = salary.rows.filter((r) => r.group === group);
      if (!rows.length) continue;
      $('<tr class="ac-group"><th colspan="3"></th></tr>')
        .appendTo(table)
        .find('th')
        .text(group === 'Earnings' && salary.ctc_split ? 'CTC allocation' : group);
      for (const r of rows) row(r.label, r);
    }
    row('Employer contributions', t.employer, 'ac-total');
    row('Employee deductions', t.deductions, 'ac-total');
    row('Estimated take-home', t.net, 'ac-total');
    if (lines?.length) {
      const details = $('<details><summary>Calculation details and eligibility</summary></details>').appendTo(
        result,
      );
      for (const line of lines)
        $('<p>')
          .text([line.label, line.detail || line.calculation, line.eligibility].filter(Boolean).join(' · '))
          .appendTo(details);
    }
  }
  function invalidate() {
    sequence++;
    match.empty();
    candidate = null;
    if (!automatic()) return;
    if (quote && accepted === fingerprint()) render(original);
    else result.text(quote ? 'Salary inputs changed. Calculate again before saving.' : '');
  }
  root.on('input change', '.offer-controls input,.offer-controls select', invalidate);
  function switchTo(next) {
    mode = next;
    d.dirty = true;
    display();
    invalidate();
    refresh();
  }
  root.on('click', '[data-mode]', function () {
    const next = this.dataset.mode;
    if (next === mode) return;
    if (next === 'Manual' && quote) {
      frappe.confirm('Copy the calculated amounts into editable rows? Enter a reason before saving.', () => {
        override = true;
        quote = null;
        switchTo(next);
      });
    } else switchTo(next);
  });
  function request() {
    const args = context();
    if (!args.employee || !args.day) frappe.throw('Choose an employee and joining date first.');
    return args;
  }
  root.find('[data-load]').on('click', async () => {
    const n = ++sequence,
      key = fingerprint();
    const a = await api('offer_assignment', request());
    if (n !== sequence || key !== fingerprint()) return;
    if (!a) return match.text('No current assignment. Enter proposed terms.');
    if (a.allow_import) {
      match.text(a.salary_structure + ' · ');
      $('<button type="button" class="btn btn-default">Import exact salary breakdown</button>')
        .appendTo(match).on('click', () => {
          if (key === fingerprint()) calculate(true);
        });
      return;
    }
    match.text(
      a.salary_structure +
        (a.salary_structure !== template.offer_structure ? ' · Differs from template default' : '') +
        (a.annual_ctc ? ' · Annual CTC ' + a.annual_ctc : ' · Enter agreed CTC separately.'),
    );
    $('<button type="button" class="btn btn-default">Load assignment</button>')
      .appendTo(match)
      .on('click', () => {
        if (key !== fingerprint()) return;
        field('structure').val(a.salary_structure);
        field('basis').val('Annual');
        field('amount').val(a.annual_ctc || '');
        field('pf').val(a.pf_override_method === 'Company Rule' ? 'Company rule' : '');
        field('esi').val('');
        invalidate();
      });
  });
  root.find('[data-calc]').on('click', () => calculate(false));
  async function calculate(importAssigned) {
    const n = ++sequence,
      key = fingerprint();
    const args = request();
    result.text('Calculating…');
    try {
      const out = await api('calculate_offer', { ...args, options: importAssigned ? {source:'assignment', ...labelOptions()} : inputs() });
      if (n !== sequence || key !== fingerprint()) return;
      candidate = { key, salary: out.salary };
      render(out.salary, out.lines, importAssigned);
      refresh('salary');
      if (importAssigned) {
        match.text('Imported from ' + out.assignment.salary_structure + ' · Review the fixed amounts below.');
      } else if (!out.assignment) {
        match.text('');
      } else {
        const a = out.assignment;
        const mismatch =
          a.salary_structure !== out.record.inputs.structure ||
          !a.annual_ctc ||
          Number(a.annual_ctc) !== Number(out.salary.totals.ctc.annual);
        match.text(
          mismatch
            ? 'Offer differs from current salary assignment or assignment has no annual CTC. Review both before issuing.'
            : 'Matches assigned structure and CTC.',
        );
      }
      $('<button type="button" class="btn btn-primary">Use these amounts</button>')
        .insertAfter(result.find('.ac-totals'))
        .on('click', () => {
          frappe.confirm('Replace the salary rows and CTC wording in this draft?', async () => {
            if (n !== sequence || key !== fingerprint()) return;
            const s = out.salary,
              ctc = s.totals.ctc;
            setSalary(d, s);
            for (const [k, v] of Object.entries({
              monthly_ctc: ctc.monthly,
              annual_ctc: ctc.annual,
              salary: ctc.monthly + ' per month (CTC)',
            })) {
              if (d.fields_dict[k]) await d.set_value(k, s.currency + ' ' + v);
            }
            if (importAssigned) {
              keys.forEach((k) => field(k).val(out.record.inputs[k]));
            }
            quote = out.record;
            candidate = null;
            d.dirty = true;
            original = s;
            accepted = importAssigned ? fingerprint() : key;
            result.find('button').remove();
            $('<strong class="ac-applied">Applied to this draft</strong>').prependTo(result);
            display();
            refresh();
          });
        });
    } catch (e) {
      if (n === sequence) result.text('Calculation unavailable. Check the payroll rules and inputs.');
      throw e;
    }
  }
  return {
    template(t) {
      const changing = template && template.name !== t.name;
      template = t;
      const enabled = !!t.offer_structure && t.letter_kind !== 'Letter of Intent';
      root.toggle(t.letter_kind !== 'Letter of Intent' || !!quote || override);
      root.find('[data-mode="Automatic"]').prop('disabled', !enabled);
      root
        .find('[data-disabled]')
        .text(enabled ? '' : 'An admin can enable a salary structure in Templates & settings.');
      if (!enabled && !quote) mode = 'Manual';
      if (changing && !quote && !override && !letter) mode = enabled ? 'Automatic' : 'Manual';
      if (!initialized) {
        mode = quote || (!letter && enabled) ? 'Automatic' : 'Manual';
        if (quote) {
          accepted = fingerprint();
          render(original);
        }
        initialized = true;
      }
      if (!quote) field('structure').val(t.offer_structure || '');
      display();
      invalidate();
      return enabled;
    },
    invalidate,
    preview(v) {
      if (!automatic()) return '';
      const key = fingerprint();
      const valid = quote && accepted === key;
      const salary = candidate?.key === key ? candidate.salary : valid ? original : null;
      v.salary_breakup = salary;
      if (!salary) {
        v.salary = v.monthly_ctc = v.annual_ctc = '';
        return 'Calculate salary to include the annexure.';
      }
      const t = salary.totals.ctc;
      v.monthly_ctc = salary.currency + ' ' + t.monthly;
      v.annual_ctc = salary.currency + ' ' + t.annual;
      v.salary = v.monthly_ctc + ' per month (CTC)';
      return candidate ? 'Review the calculation before applying it.' : '';
    },
    payload() {
      if (!automatic()) {
        const reason = root.find('[data-reason] input').val().trim();
        if (override && !reason) frappe.throw('Enter a reason for replacing the calculated amounts.');
        return override ? { override_reason: reason } : {};
      }
      if (!template?.offer_structure) frappe.throw('Select an enabled template or switch to manual entry.');
      if (candidate || !quote || fingerprint() !== accepted)
        frappe.throw('Calculate, review and accept the new amounts before saving.');
      return {
        offer: quote,
        salary_breakup: original,
        joining_date: get('joining_date'),
        monthly_ctc: get('monthly_ctc'),
        annual_ctc: get('annual_ctc'),
        salary: get('salary'),
      };
    },
  };
};
