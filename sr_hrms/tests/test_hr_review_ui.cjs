const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.join(__dirname, '..');
const frappe = {listview_settings: {}, datetime: {get_today: () => '2026-10-22'}};
const context = vm.createContext({frappe, __: value => value});
for (const file of ['native_employee_list.js', 'native_salary_structure_assignment_list.js']) {
    vm.runInContext(fs.readFileSync(path.join(root, 'public/js', file), 'utf8'), context);
}
const employees = frappe.listview_settings.Employee;
assert.equal(JSON.stringify(employees.filters), '[]', 'Directory must include pending onboarding and historical employees');
assert.equal(employees.get_indicator({status:'Active',custom_sr_status:'Pending Onboarding'})[0], 'Pending Onboarding');
assert.equal(employees.get_indicator({status:'Active',custom_sr_status:'On Leave'})[2], 'custom_sr_status,=,On Leave');
const salary = frappe.listview_settings['Salary Structure Assignment'];
assert.equal(salary.get_indicator({docstatus:1,status:'Active',from_date:'2026-09-01'})[0], 'Active salary');
assert.deepEqual(Array.from(salary.get_indicator({status:'Approved',from_date:'2026-11-01'})),
    ['Starts 2026-11-01', 'blue', 'status,=,Approved']);
assert.match(salary.get_indicator({status:'Active',from_date:'2026-09-01',to_date:'2026-10-01'})[0], /^Ended/);
assert.equal(salary.get_indicator({status:'Pending Approval',from_date:'2026-09-01'})[0], 'Pending Approval');
const handlers=[];
frappe.ui={form:{on:(_doctype,events)=>handlers.push(events)}};
vm.runInContext(fs.readFileSync(path.join(root,'public/js/native_employee_form.js'),'utf8'),context);
const values={};
handlers[0].onload({is_new:()=>true,doc:{},fields_dict:{},
    meta:{fields:[{fieldname:'custom_sr_ui_profile_tab',fieldtype:'Tab Break'}]},
    set_value:(field,value)=>{values[field]=value;}});
assert.equal(values.custom_sr_status,'Pending Onboarding');
const schema=JSON.parse(fs.readFileSync(path.join(root,'setup/contracts/salary_structure_assignment.json'),'utf8'));
frappe.meta={get_docfield:(_doctype,field)=>schema.fields.find(df=>df.fieldname===field)};
const view={columns:[{type:'Subject'},{type:'Tag'},{type:'Status'},{type:'Field',df:{fieldname:'company'}}],render_header:()=>{}};
salary.onload(view);
assert.ok(view.columns.filter(c=>c.type==='Field').every(c=>c.df));
assert.equal(view.columns.filter(c=>c.type==='Field').map(c=>c.df.fieldname).join(','),'salary_structure,monthly_gross,from_date,to_date');
handlers.length=0;
frappe.ui.form.handlers={};
frappe.user={has_role:()=>false};
vm.runInContext(fs.readFileSync(path.join(root,'public/js/native_payroll_entry_form.js'),'utf8'),context);
for (const type of ['Regular','Off-cycle']) {
    let options;
    handlers[0].refresh({doc:{payroll_type:type},is_new:()=>true,set_intro:()=>{},clear_custom_buttons:()=>{},
        set_df_property:(field,property,value)=>{if(field==='payroll_type'&&property==='options')options=value;}});
    assert.equal(options,type==='Regular'?'Regular':'Regular\nOff-cycle');
}
console.log('12 HR list, onboarding and payroll behavior checks passed');
