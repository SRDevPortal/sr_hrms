const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..');

function load(file) {
  const events = {};
  const frappe = {
    ui: {form: {handlers: {}, on: (name, handlers) => {events[name] = {...events[name], ...handlers};}}},
    session: {user: 'employee@example.test'},
    user: {has_role: () => false},
    call: async () => ({message: true}),
    prompt: () => {},
  };
  vm.runInNewContext(fs.readFileSync(path.join(root, file), 'utf8'), {
    frappe, __: x => x, sr_hrms: {update_request_guidance: () => {}, run_request_action: () => {}}
  });
  return {events, frappe};
}

for (const [folder, title] of [['early_departure_request', 'Early Departure Request'], ['overtime_approval', 'Overtime Approval']]) {
  test(`${title}: requester sees no approval controls`, async () => {
    const {events} = load(`sr_hrms/doctype/${folder}/${folder}.js`);
    const buttons = [];
    await events[title].refresh({is_new: () => false, is_dirty: () => false,
      doc: {status: 'Pending Approval'}, call: async () => ({message: {submit: false, review: false, cancel: true}}),
      add_custom_button: label => buttons.push(label)});
    assert.deepEqual(buttons, ['Cancel request']);
  });
  test(`${title}: designated reviewer gets review controls`, async () => {
    const {events} = load(`sr_hrms/doctype/${folder}/${folder}.js`);
    const buttons = [];
    await events[title].refresh({is_new: () => false, is_dirty: () => false,
      doc: {status: 'Pending Approval'}, call: async () => ({message: {submit: false, review: true, cancel: false}}),
      add_custom_button: label => buttons.push(label)});
    assert.deepEqual(buttons, ['Approve', 'Reject']);
  });
}

test('An assigned non-HR manager sees leave review controls', async () => {
  const {events} = load('public/js/native_leave_application_form.js');
  const buttons = [];
  await events['Leave Application'].refresh({fields_dict: {}, is_new: () => false, is_dirty: () => false,
    doc: {name: 'LEAVE', employee: 'SUBORDINATE', status: 'Pending Approval', custom_sr_approval_policy: 'POLICY'},
    set_df_property: () => {}, add_custom_button: label => buttons.push(label)});
  assert.deepEqual(buttons, ['Approve', 'Reject']);
});

test('OT review actions send the displayed stage to reject stale double clicks', async () => {
  const {events, frappe} = load('sr_hrms/doctype/overtime_approval/overtime_approval.js');
  const buttons = {}, calls = [];
  frappe.prompt = (_, callback) => callback({review_notes: 'Reviewed'});
  const frm = {is_new: () => false, is_dirty: () => false,
    doc: {status: 'Pending Approval', rules_snapshot: JSON.stringify({stage_index: 2})},
    call: async (method, args) => {
      if (method === 'allowed_actions') return {message: {review: true}};
      calls.push({method, args}); return {};
    }, reload_doc: () => {}, add_custom_button: (label, callback) => buttons[label] = callback};
  await events['Overtime Approval'].refresh(frm);
  await buttons.Approve();
  buttons.Reject();
  assert.equal(calls[0].args.expected_stage, 2);
  assert.equal(calls[1].args.expected_stage, 2);
  assert.equal(calls[1].args.review_notes, 'Reviewed');
});

test('An unassigned non-HR user does not get leave review controls', async () => {
  const {events, frappe} = load('public/js/native_leave_application_form.js');
  frappe.call = async () => ({message: false});
  const buttons = [];
  await events['Leave Application'].refresh({fields_dict: {}, is_new: () => false, is_dirty: () => false,
    doc: {name: 'LEAVE', employee: 'SUBORDINATE', status: 'Pending Approval', custom_sr_approval_policy: 'POLICY'},
    set_df_property: () => {}, add_custom_button: label => buttons.push(label)});
  assert.deepEqual(buttons, []);
});

test('OT approval history escapes reviewer notes before rendering', async () => {
  const {events, frappe} = load('sr_hrms/doctype/overtime_approval/overtime_approval.js');
  frappe.utils = {escape_html: value => value.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')};
  let html = '';
  await events['Overtime Approval'].refresh({is_new: () => false, is_dirty: () => false,
    doc: {approval_history: JSON.stringify([{stage: 'Manager', action: 'Approved', note: '<img src=x onerror=alert(1)>'}])},
    fields_dict: {approval_history_view: {$wrapper: {html: value => {html = value;}}}},
    call: async () => ({message: {}}), add_custom_button: () => {}});
  assert.ok(html.includes('Manager'));
  assert.ok(html.includes('&lt;img'));
  assert.ok(!html.includes('<img'));
});
