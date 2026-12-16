// Exercise the actual dialog field builder without a browser or live mutations.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname,
  '../sr_hrms/page/appointment_letters/appointment_letters.js'), 'utf8');
const start = source.indexOf('    function masterChoices(');
const end = source.indexOf('    fields.push(...salaryFields', start);
assert(start > 0 && end > start);
const build = new Function('masterOptions', 'letter', 'overview', 'headOptions', 'frappe',
  source.slice(start, end) + '\nreturn fields;');
const masters = {designation:['Engineer'], department:['Operations'],
  employment_type:['Full Time'], work_location:[]};
const overview = {templates:[{name:'T-1',title:'Appointment'}],
  tokens:['employee_name','employee_id','company','designation','department',
    'employment_type','work_location','joining_date','issue_date','reporting_time','probation']};
function fields(letter) {
  return Object.fromEntries(build(masters, letter, overview, {company:'Buopso',items:[]},
    {model:{unscrub:value=>value}}).filter(f=>f.fieldname).map(f=>[f.fieldname,f]));
}
const fresh = fields(null);
for (const key of Object.keys(masters)) {
  assert.equal(fresh[key].fieldtype, 'Select');
  assert.deepEqual(fresh[key].options, ['',...masters[key]]);
}
assert.equal(fresh.joining_date.fieldtype, 'Date');
assert.equal(fresh.issue_date.fieldtype, 'Date');
assert.equal(fresh.reporting_time.fieldtype, 'Time');
assert.equal(fresh.probation.fieldtype, 'Data');
const edited = fields({values:{designation:'Previous title',work_location:'Previous office'}});
assert(edited.designation.options.includes('Previous title'));
assert.equal(edited.designation.default, 'Previous title');
assert(edited.work_location.options.includes('Previous office'));
assert.deepEqual(masters.work_location, []);
console.log('Appointment field types, company dropdowns and legacy draft values passed');

// Search results, selection and reopened drafts share this label.
const labelStart = source.indexOf('    const employeeSeparator');
const labelEnd = source.indexOf('    async function searchEmployees', labelStart);
assert(labelStart > 0 && labelEnd > labelStart);
const labelFor = new Function('frappe', source.slice(labelStart, labelEnd) + '\nreturn employeeLabel;');
const person = {employee_name: 'Test Employee', email: 'employee@example.test'};
const eternity = labelFor({boot: {sitename: 'eternityerp.m.frappe.cloud'}});
assert.equal(eternity(person), 'Test Employee — employee@example.test');
assert.equal(eternity({...person, email: null}), 'Test Employee — No email configured');
for (const sitename of ['other.m.frappe.cloud', undefined]) {
  assert.equal(labelFor({boot: {sitename}})(person), 'Test Employee ? employee@example.test');
}
