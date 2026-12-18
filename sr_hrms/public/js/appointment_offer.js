// The server owns all calculations. Keep the manual grid intact until HR accepts a quote.
window.appointmentOffer = function (d, letter, choices, api, setSalary, refresh) {
  const root = d.fields_dict.offer_panel.$wrapper;
  // Field dependencies can refresh grid visibility after d.set_value.
  d.fields_dict.salary_rows.$wrapper.addClass('al-offer-grid');
  root.html(`
    <style>.al-offer-active .al-offer-grid{display:none!important}</style>
    <label>Salary annexure
      <select class="form-control" name="mode"><option>Manual</option><option>Automatic</option></select>
    </label>
    <div class="offer-controls">
      <p>Use the approved payroll rules effective on the joining date. Employer shares are included in CTC. Use the same cost sharing in payroll. No payroll records will be created.</p>
      <label>Salary structure<select class="form-control" name="structure"></select></label>
      <button type="button" class="btn btn-default" data-load>Check assignment</button>
      <div data-match role="status"></div>
      <label>CTC basis<select class="form-control" name="basis"><option>Monthly</option><option>Annual</option></select></label>
      <label>Agreed CTC<input class="form-control" name="amount" inputmode="decimal"></label>
      <label>PF<select class="form-control" name="pf"><option value="">Confirm</option><option>Company rule</option><option>Not applicable</option></select></label>
      <label>ESIC coverage<select class="form-control" name="esi"><option value="">Confirm</option><option>Yes</option><option>No</option></select></label>
      <button type="button" class="btn btn-primary" data-calc>Calculate and review</button>
      <div role="status" data-result></div>
    </div>
    <label data-reason>Reason for manual override<input class="form-control" maxlength="500"></label>`);
  const field = (name) => root.find('[name="' + name + '"]');
  const result = root.find('[data-result]');
  const match = root.find('[data-match]');
  const automatic = () => field('mode').val() === 'Automatic';
  const get = (name) => d.get_value(name);
  let quote = letter?.offer,
    original = letter?.salary_breakup;
  let accepted,
    template,
    sequence = 0,
    override = false,
    initialized = false;
  const keys = ['structure', 'amount', 'basis', 'pf', 'esi'];
  const inputs = () => Object.fromEntries(keys.map((k) => [k, field(k).val()]));
  const context = () => ({ employee: get('employee'), day: get('joining_date') });
  const fingerprint = () => JSON.stringify([context(), get('template'), inputs()]);
  field('structure').append(new Option('Choose a structure', ''));
  choices.forEach((s) =>
    field('structure').append(new Option(s.structure_name + ' (' + s.currency + ')', s.name)),
  );
  if (quote) keys.forEach((k) => field(k).val(quote.inputs[k]));
  function display() {
    const auto = automatic();
    root.closest('.al-editor-dialog').toggleClass('al-offer-active', auto);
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
      d.fields_dict[k].$wrapper.toggle(
        !auto && (get('include_salary') || !['salary_rows', 'salary_notes', 'salary_currency'].includes(k)),
      );
    }

    for (const k of ['monthly_ctc', 'annual_ctc', 'salary']) {
      if (d.fields_dict[k]) d.set_df_property(k, 'read_only', Number(auto));
    }
  }
  function render(salary, lines) {
    result.empty();
    const table = $(
      '<table class="table table-bordered"><thead><tr><th>Component</th><th>Monthly</th><th>Annual</th></tr></thead></table>',
    ).appendTo(result);
    const row = (label, amounts) => {
      const tr = $('<tr>').appendTo(table);
      [label, amounts.monthly, amounts.annual].forEach((v) => $('<td>').text(v).appendTo(tr));
    };
    salary.rows.forEach((r) => row(r.group + ' · ' + r.label, r));
    for (const [k, label] of Object.entries({
      gross: 'Gross',
      deductions: 'Employee deductions',
      employer: 'Employer contributions',
      ctc: 'CTC',
      net: 'Estimated take-home',
    }))
      row(label, salary.totals[k]);
    $('<p>').text(salary.notes).appendTo(result);
    for (const line of lines || [])
      $('<div>')
        .text([line.label, line.calculation, line.eligibility, line.detail].filter(Boolean).join(' · '))
        .appendTo(result);
  }
  function invalidate() {
    sequence++;
    match.empty();
    if (!automatic()) return;
    if (!quote || accepted !== fingerprint()) result.text('Calculate again to review the current inputs.');
    else if (!result.find('table').length) render(original);
  }
  root.on('input change', '.offer-controls input,.offer-controls select', invalidate);
  field('mode').on('change', () => {
    sequence++;
    if (!automatic() && quote) {
      field('mode').val('Automatic');
      frappe.confirm('Copy the calculated amounts into editable rows? Enter a reason before saving.', () => {
        override = true;
        quote = null;
        field('mode').val('Manual');
        display();
      });
    } else {
      display();
      invalidate();
    }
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
  root.find('[data-calc]').on('click', async () => {
    const n = ++sequence,
      key = fingerprint();
    const args = request();
    result.text('Calculating…');
    try {
      const out = await api('calculate_offer', { ...args, options: inputs() });
      if (n !== sequence || key !== fingerprint()) return;
      render(out.salary, out.lines);
      if (!out.assignment) {
        match.text(
          'New offer. Confirm the same structure, eligibility and employer costs when creating the payroll assignment.',
        );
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
        .appendTo(result)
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
            quote = out.record;
            original = s;
            accepted = key;
            result.find('button').remove();
            display();
            refresh();
          });
        });
    } catch (e) {
      if (n === sequence) result.text('Calculation unavailable. Check the payroll rules and inputs.');
      throw e;
    }
  });
  return {
    template(t) {
      const changing = template && template.name !== t.name;
      template = t;
      const enabled = !!t.offer_structure && t.letter_kind !== 'Letter of Intent';
      root.toggle(enabled || !!quote || override);
      if (!enabled && !quote) field('mode').val('Manual');
      if (changing && !quote && !override && !letter) field('mode').val(enabled ? 'Automatic' : 'Manual');
      if (!initialized) {
        field('mode').val(quote || (!letter && enabled && t.offer_structure) ? 'Automatic' : 'Manual');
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
    payload() {
      if (!automatic()) {
        const reason = root.find('[data-reason] input').val().trim();
        if (override && !reason) frappe.throw('Enter a reason for replacing the calculated amounts.');
        return override ? { override_reason: reason } : {};
      }
      if (!template?.offer_structure) frappe.throw('Select an enabled template or switch to manual entry.');
      if (!quote || fingerprint() !== accepted)
        frappe.throw('Calculate, review and accept the new amounts before saving.');
      return {
        offer: quote,
        joining_date: get('joining_date'),
        monthly_ctc: get('monthly_ctc'),
        annual_ctc: get('annual_ctc'),
        salary: get('salary'),
      };
    },
  };
};
