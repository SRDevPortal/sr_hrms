const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');

test('schedule assignment uses permission-aware search without login or active-only filters', () => {
  let handlers;
  vm.runInNewContext(fs.readFileSync('sr_hrms/doctype/work_schedule_assignment/work_schedule_assignment.js', 'utf8'), {
    __: value => value,
    frappe: {ui: {form: {on: (name, value) => { handlers = value; }}}},
  });
  const queries = {};
  const descriptions = [];
  const frm = {doc: {company: 'Company A'},
    set_query: (field, query) => { queries[field] = query; },
    set_df_property: (...args) => descriptions.push(args)};
  handlers.setup(frm);
  assert.equal(queries.employee().query, 'sr_hrms.api.employee_search.search');
  assert.equal(queries.employee().filters, undefined);
  assert.equal(queries.work_schedule().filters.company, 'Company A');
  frm.doc.company = 'Company B';
  assert.equal(queries.work_schedule().filters.company, 'Company B');
  assert.match(descriptions[0][2], /initial suggestions/);
});
