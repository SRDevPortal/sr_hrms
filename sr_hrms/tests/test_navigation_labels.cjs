// Integration with the installed Frappe search implementation, not a replacement search.
// Usage: node tests/test_navigation_labels.cjs <frappe public/js/frappe> <boot fixture>
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const assert = require('node:assert/strict');
const [frappeDir, bootFile] = process.argv.slice(2);
const boot = JSON.parse(fs.readFileSync(bootFile, 'utf8'));
const context = {
  frappe: {boot, _messages: boot.__messages, search: {}, provide() {}, router: {
    slug: text => text.toLowerCase().replaceAll(' ', '-'),
  }},
  $: {each: (obj, callback) => Object.entries(obj).forEach(([key,value]) => callback(key,value)),
      format: (text, values) => text.replace(/\{(\d+)\}/g, (_, i) => values[i])},
};
context.window = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(frappeDir,'translate.js'),'utf8'), context);
vm.runInContext(fs.readFileSync(path.join(frappeDir,'ui/toolbar/fuzzy_match.js'),'utf8').replace('export function', 'function'), context);
vm.runInContext(fs.readFileSync(path.join(frappeDir,'ui/toolbar/search_utils.js'),'utf8').replace(/^import .*;$/m, ''), context);
const search = context.frappe.search.utils;
for (const [method, query, route] of [
  ['get_workspaces', 'HRMS', ['hrms']],
  ['get_workspaces', 'People Operations', ['people-operations-hro']],
  ['get_reports', 'Payroll Readiness', ['query-report','Payroll Readiness HRO']],
  ['get_reports', 'Employee Leave Balance', ['query-report','Employee Leave Balance HRO']],
  ['get_pages', 'Holiday Calendar', ['holiday-calendar-hro']],
]) {
  const results = search[method](query);
  assert(results.length > 0, `${method}: missing ${query}`);
  assert(results.some(row => JSON.stringify(row.route) === JSON.stringify(route)), `${query}: route changed`);
  for (const result of results) {
    assert(!/\bHRO\b/.test(result.label.replace(/<[^>]+>/g,'')), result.label);
    assert(!/\bHRO\b/.test(result.value), result.value);
  }
}
for (const method of ['get_workspaces','get_reports','get_pages']) {
  for (const row of search[method]('hro')) {
    assert(!/\bHRO\b/.test(row.label.replace(/<[^>]+>/g,'')), row.label);
  }
}
assert.equal(context.__('Admin HRO'), 'Admin');
assert.equal(context.__('Employee'), 'Employee');
assert.equal(context.__('Sales Invoice'), 'Sales Invoice');
console.log('Frappe search: clean labels, original destinations and role display verified');
