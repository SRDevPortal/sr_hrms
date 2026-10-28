const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const handlers = {};
const context = {
  flt: value => Number(value) || 0,
  __: value => value,
  frappe: {ui: {form: {handlers: {}, on(dt, events) {
    handlers[dt] = {...handlers[dt], ...events};
  }}}, throw(message) {throw new Error(message);}},
};
for (const file of ['native_leave_allocation_form.js', 'native_salary_slip_form.js']) {
  vm.runInNewContext(fs.readFileSync(`public/js/${file}`, 'utf8'), context);
}
const form = (doc, isNew = true) => ({doc, is_new: () => isNew,
  set_value(values) {Object.assign(doc, values);}});
const allocation = handlers['Leave Allocation'];
let f = form({allocated_leaves: 12, carried_forward_leaves: 3, earned_leaves: 2,
  expired_leaves: 1, encashed_leaves: 2, transferred_leaves: 1, used_leaves: 4});
allocation.validate(f);
assert.equal(f.doc.total_leaves_allocated, 13);
assert.equal(f.doc.total_allocated_leaves, 13);
assert.equal(f.doc.new_leaves_allocated, 14);
assert.equal(f.doc.balance_leaves, 9);
f.doc.allocated_leaves = 0;
allocation.allocated_leaves(f);
assert.equal(f.doc.total_leaves_allocated, 1);
assert.equal(f.doc.balance_leaves, -3); // Never hide invalid negative balances.
f = form({}); allocation.validate(f);
assert.equal(f.doc.total_leaves_allocated, 0); // Valid opening monthly allocation.
f = form({custom_sr_managed: 1, allocated_leaves: 1.5}, false);
allocation.validate(f); assert.equal(f.doc.total_leaves_allocated, 1.5);
f = form({total_leaves_allocated: 9}, false);
allocation.validate(f); assert.deepEqual(f.doc, {total_leaves_allocated: 9});
const salary = handlers['Salary Slip'];
assert.throws(() => salary.validate(form({})), /Generate Salary Slips from a Payroll Entry/);
assert.doesNotThrow(() => salary.validate(form({payroll_entry: 'PAY-TEST'})));
assert.doesNotThrow(() => salary.validate(form({}, false)));
console.log('PASS: allocation totals, zero/fractional credits, negative balance preservation, unmanaged records and salary generation guidance');
