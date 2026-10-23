const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const frappe = {listview_settings: {}, datetime: {get_today: () => '2026-10-23'}};
for (const name of ['allocation', 'application']) vm.runInNewContext(fs.readFileSync(`public/js/native_leave_${name}_list.js`, 'utf8'), {frappe, __: value => value});
const allocation = frappe.listview_settings['Leave Allocation'];
const base = {custom_sr_managed: 1, docstatus: 1, status: 'Active', from_date: '2026-10-01', to_date: '2026-10-31'};
assert.equal(allocation.get_indicator(base)[0], 'Active allocation');
assert.equal(allocation.get_indicator({...base, from_date: '2026-10-26'})[0], 'Granted - upcoming');
assert.equal(allocation.get_indicator({...base, to_date: '2026-10-22'})[0], 'Expired');
assert.equal(allocation.get_indicator({...base, status: 'Closed'})[0], 'Closed');
assert.equal(allocation.get_indicator({...base, docstatus: 2})[0], 'Cancelled');
assert.equal(allocation.get_indicator({...base, custom_sr_managed: 0, docstatus: 0})[0], 'Draft');
const request = frappe.listview_settings['Leave Application'];
// Frappe places Tag before Status. The visible second column must be Status,
// even when the native list initially omits an indicator column.
frappe.meta = {get_docfield: (_doctype, fieldname) => ({fieldname})};
const listview = {columns: [{type:'Subject'}, {type:'Tag'}],
    page: {main: {addClass() {}}}, render_header() {}};
request.onload(listview);
assert.equal(listview.columns[1].type, 'Status');
assert.equal(listview.columns.some(column => column.type === 'Tag'), false);
for (const status of ['Draft', 'Pending Approval', 'Approved', 'Rejected', 'Cancelled']) {
    assert.equal(request.get_indicator({status, docstatus: status === 'Approved' ? 1 : 0})[0], status);
}
assert.equal(request.get_indicator({status: 'Approved', docstatus: 2})[0], 'Cancelled');
assert.ok(request.has_indicator_for_draft && request.has_indicator_for_cancelled);
console.log('12 allocation/request status cases passed.');
