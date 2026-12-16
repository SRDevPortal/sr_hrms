const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('node:fs').readFileSync(require('node:path').join(
  __dirname, '../sr_hrms/page/letterhead_studio/letterhead_studio.js'), 'utf8');

async function openStudio(canDelete, items) {
  const result = {events: {}, calls: []};
  const node = {
    appendTo() { return this; },
    html(value) { result.html = value; },
    on(event, selector, callback) { result.events[selector] = callback; },
  };
  const frappe = {
    pages: {'letterhead-studio': {}},
    ui: {make_app_page: () => ({main: node})},
    utils: {escape_html: text => text.replaceAll('<', '&lt;').replaceAll('>', '&gt;')},
    show_alert() {},
    confirm(message, accept) { result.confirm = accept; result.prompt = message; },
    async call(request) {
      result.calls.push(request);
      return {message: {company: 'Example Co', items, can_delete: canDelete}};
    },
  };
  vm.runInNewContext(source, {frappe, $: () => node, document: {}});
  frappe.pages['letterhead-studio'].on_page_load({});
  await new Promise(resolve => setImmediate(resolve));
  return result;
}

const row = {name: 'Lab <A>', brand: 'Example', company: 'Example Co', modified: 'v1'};
const click = {currentTarget: {dataset: {delete: row.name}}};

test('empty company starts without stock artwork', async () => {
  const studio = await openStudio(true, []);
  assert.match(studio.html, /No active letterheads/);
  assert.match(studio.html, /New letterhead/);
  assert.doesNotMatch(studio.html, /data-delete/);
});

test('disabled records stay hidden until requested and delete requires confirmation', async () => {
  const studio = await openStudio(true, [{...row, disabled: 1}]);
  assert.doesNotMatch(studio.html, /Lab/);
  studio.events['[data-disabled]']();
  assert.match(studio.html, /data-delete="Lab &lt;A&gt;"/);
  studio.events['[data-delete]'](click);
  assert.equal(studio.calls.length, 1);
  assert.match(studio.prompt, /Lab &lt;A&gt;/);
  await studio.confirm();
  assert.equal(studio.calls[1].method, 'sr_hrms.services.letterheads.remove');
  assert.equal(studio.calls[1].args.name, row.name);
  assert.equal(studio.calls[1].args.modified, 'v1');
  assert.equal(studio.calls[2].method, 'sr_hrms.services.letterheads.listing');
});

test('no delete button for HR staff, unassigned heads or either default', async () => {
  for (const [admin, values] of [[false, {}], [true, {company: ''}], [true, {default: 1}], [true, {site_default: 1}]]) {
    const studio = await openStudio(admin, [{...row, ...values}]);
    assert.doesNotMatch(studio.html, /data-delete/);
    assert.match(studio.html, /data-edit/);
  }
});
