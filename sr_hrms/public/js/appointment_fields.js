// Keep custom names out of Frappe's core field namespace.
window.appointmentFields = (() => {
  const sources = {
    employee_name: 'Employee name',
    employee_id: 'Employee ID',
    company: 'Company',
    designation: 'Designation',
    department: 'Department',
    employment_type: 'Employment type',
    work_location: 'Work location',
    joining_date: 'Joining date',
  };
  function select(options, current) {
    const input = $('<select class="form-control">');
    for (const [key, label] of options) input.append(new Option(label, key));
    return input.val(current || '');
  }
  function control(type, choices, value) {
    if (type === 'Dropdown' || type === 'Yes/No') {
      const list = type === 'Yes/No' ? ['Yes', 'No'] : choices;
      return select([['', 'Choose…'], ...list.map((x) => [x, x])], value);
    }
    const kind = type === 'Date' ? 'date' : ['Number', 'Currency'].includes(type) ? 'number' : 'text';
    return $('<input class="form-control" maxlength="500">')
      .attr({ type: kind, step: type === 'Currency' ? '0.01' : 'any' })
      .val(value ?? '');
  }
  function builder(dialog, template) {
    const host = dialog.fields_dict.field_builder.$wrapper;
    host.html(
      '<div class="af-builder"><div class="af-head"><strong>Custom fields</strong><button type="button" class="btn btn-default" data-add>+ Add field</button></div><p>Use a placeholder in the wording or policies to choose its exact location. Other filled fields appear in order below the letter text.</p><div data-list></div></div>',
    );
    const list = host.find('[data-list]');
    const rows = JSON.parse(JSON.stringify(template.letter_fields || []));
    function draw(openIndex = -1) {
      list.empty();
      rows.forEach((row, index) => {
        const card = $('<details class="af-card">')
          .prop('open', index === openIndex)
          .appendTo(list);
        const summary = $('<summary>').appendTo(card);
        const caption = $('<b>').appendTo(summary);
        const token = $('<code>').appendTo(summary);
        function title() {
          caption.text(index + 1 + '. ' + (row.label || 'New field') + (row.hidden ? ' · Hidden' : ''));
          token.text(row.key ? '{{' + row.key + '}}' : '');
        }
        title();
        const grid = $('<div class="af-grid">').appendTo(card);
        function add(label, key, input) {
          const wrap = $('<label>').text(label).appendTo(grid);
          input
            .attr('data-setting', key)
            .appendTo(wrap)
            .on('input change', function () {
              row[key] = this.type === 'checkbox' ? this.checked : this.value;
              if (key === 'choices')
                row.choices = this.value
                  .split('\n')
                  .map((s) => s.trim())
                  .filter(Boolean);
              if (key === 'label' && !row.fixed) {
                const slug = row.label
                  .toLowerCase()
                  .trim()
                  .replace(/[^a-z0-9]+/g, '_')
                  .replace(/^_+|_+$/g, '')
                  .slice(0, 50);
                row.key = 'cf_' + (/^[a-z]/.test(slug) ? slug : row.fallback);
              }
              title();
            });
          return input;
        }
        add(
          'Field label',
          'label',
          $('<input class="form-control" maxlength="80" placeholder="e.g. Grace period">').val(row.label),
        );
        const types = ['Text', 'Number', 'Date', 'Dropdown', 'Currency', 'Yes/No'];
        add(
          'Field type',
          'type',
          select(
            types.map((t) => [t, t]),
            row.type,
          ),
        ).on('change', () => {
          row.default = '';
          row.source = '';
          draw(index);
        });
        if (row.type === 'Dropdown') {
          add(
            'Choices, one per line',
            'choices',
            $('<textarea class="form-control" rows="4">').val((row.choices || []).join('\n')),
          ).on('change', () => {
            const input = grid.find('[data-setting=default]');
            if (!row.choices.includes(row.default)) row.default = '';
            input.empty().append(new Option('Choose…', ''));
            row.choices.forEach((s) => input.append(new Option(s, s)));
            input.val(row.default);
          });
        }
        if (row.type === 'Currency')
          add(
            'Currency code',
            'currency',
            $('<input class="form-control" maxlength="3">').val(row.currency || 'INR'),
          );
        if (['Text', 'Date'].includes(row.type)) {
          const choices = Object.entries(sources).filter(
            ([key]) => (key === 'joining_date') === (row.type === 'Date'),
          );
          add('Auto-fill from employee', 'source', select([['', 'No auto-fill'], ...choices], row.source));
        }
        add('Default value', 'default', control(row.type, row.choices || [], row.default));
        const checks = $('<div class="af-checks">').appendTo(grid);
        for (const [label, key] of [
          ['Required', 'required'],
          ['Hide field', 'hidden'],
        ]) {
          const box = add(label, key, $('<input type="checkbox">').prop('checked', !!row[key]));
          box.parent().appendTo(checks);
        }
        const actions = $('<div class="af-actions">').appendTo(card);
        function action(name, fn, disabled = false) {
          $('<button type="button" class="btn btn-default">')
            .text(name)
            .prop('disabled', disabled)
            .on('click', fn)
            .appendTo(actions);
        }
        function move(to) {
          rows.splice(to, 0, rows.splice(index, 1)[0]);
          draw(to);
        }
        action('↑ Move up', () => move(index - 1), index === 0);
        action('↓ Move down', () => move(index + 1), index === rows.length - 1);
        action('Copy placeholder', async () => {
          if (!row.label.trim()) return frappe.msgprint('Enter a field label first.');
          row.fixed = true;
          const value = '{{' + row.key + '}}';
          try {
            await navigator.clipboard.writeText(value);
            frappe.show_alert({ message: 'Placeholder copied', indicator: 'green' });
          } catch {
            window.prompt('Copy this placeholder', value);
          }
        });
        action('Remove', () =>
          frappe.confirm('Remove this field? Also remove its placeholder from the wording.', () => {
            rows.splice(index, 1);
            draw();
          }),
        );
      });
      host.find('[data-add]').prop('disabled', rows.length >= 40);
    }
    rows.forEach((row) => (row.fixed = true));
    host.find('[data-add]').on('click', () => {
      const fallback = 'field_' + Math.random().toString(36).slice(2, 10);
      rows.push({ label: '', type: 'Text', key: 'cf_' + fallback, fallback, default: '' });
      draw(rows.length - 1);
      list.find('[data-setting=label]').last().trigger('focus');
    });
    draw();
    return () => rows.map(({ fallback, fixed, ...row }) => row);
  }

  function editor(section, letter) {
    const pane = $('<div class="af-extra">').appendTo(section);
    const inputs = new Map();
    let definitions = [],
      defaults = {},
      initial = true;
    function draw(values) {
      pane.empty();
      inputs.clear();
      for (const field of definitions) {
        if (field.hidden) continue;
        const { key, type, label } = field;
        const start = values[key] ?? (defaults[field.source] || field.default || '');
        const title = label + (type === 'Currency' ? ' (' + field.currency + ')' : '');
        const wrap = $('<label>').text(title).appendTo(pane);
        if (field.required) $('<span class="text-danger">').text(' *').appendTo(wrap);
        const input = control(type, field.choices, start)
          .attr({ 'data-extra': key, 'aria-required': String(!!field.required) })
          .appendTo(wrap);
        inputs.set(key, input);
      }
    }
    return {
      template(t) {
        definitions = t.letter_fields || [];
        draw(initial && letter?.template === t.name ? letter.values : {});
        initial = false;
      },
      employee(values) {
        defaults = values;
        draw({});
      },
      label(key) {
        return definitions.find((field) => field.key === key)?.label || frappe.model.unscrub(key);
      },
      collect(v) {
        for (const [key, input] of inputs) {
          if (!input[0].validity.valid) {
            input[0].reportValidity();
            throw new Error('Invalid custom field value.');
          }
          v[key] = input.val() || '';
        }
      },
    };
  }
  return { builder, editor };
})();
