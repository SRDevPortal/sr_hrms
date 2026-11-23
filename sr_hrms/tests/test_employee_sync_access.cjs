const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../public/js/native_employee_list.js'), 'utf8');
for (const [owned, roles, systemAdmin, expected] of [
    [true, ['Admin HRO'], false, true],
    [true, ['System Manager'], true, true],
    [true, ['HR HRO'], false, false],
    [true, ['Employee HRO'], false, false],
    [false, ['HR HRO'], false, true],
]) {
    const buttons = [];
    const frappe = {
        listview_settings: {}, session: {user: 'test@example.invalid'},
        boot: {employee_owned_hrms_access: owned, hrms_system_admin: systemAdmin},
        user: {has_role: role => roles.includes(role)},
    };
    vm.runInNewContext(source, {frappe, __: x => x});
    frappe.listview_settings.Employee.onload({page: {add_inner_button: label => buttons.push(label)}});
    assert.equal(buttons.includes('Sync Users'), expected, JSON.stringify({owned, roles}));
}
console.log('Employee sync visibility: 5 cases passed');
