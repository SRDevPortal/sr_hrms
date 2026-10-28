const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('public/js/buopso_workspace.js', 'utf8');
const handler = source.match(/shell\.on\('click','a',function\(e\) \{([\s\S]*?)\n      \}\);/)[1];
let routes = [], closed = 0;
const frappe = {open_in_new_tab:true, set_route:r=>routes.push(r)};
const context = {frappe, URL, window:{location:{href:'https://dev.example/app/joining',origin:'https://dev.example'}},close:()=>closed++};
vm.createContext(context);
const click = vm.runInContext('(function(e){'+handler+'})', context);
function event(extra={}) { return {button:0,prevented:false,stopped:false,preventDefault(){this.prevented=true;},stopPropagation(){this.stopped=true;},...extra}; }
let e = event();
click.call({href:'https://dev.example/app/employee?status=Active#details'},e);
assert.equal(frappe.open_in_new_tab,false);
assert.deepEqual(routes,['/app/employee']);
assert.equal(e.prevented,true);assert.equal(e.stopped,true);
assert.equal(frappe.route_options.status,'Active');assert.equal(frappe.route_hash,'#details');
for (const modifier of [{ctrlKey:true},{metaKey:true},{shiftKey:true},{altKey:true},{button:1}]) {
 e=event(modifier);click.call({href:'https://dev.example/app/joining'},e);
 assert.equal(e.prevented,false);assert.equal(e.stopped,true);
}
assert.equal(routes.length,1);
for (const href of ['https://external.example/app/joining','https://dev.example/files/test.pdf']) {
 e=event();click.call({href},e);assert.equal(e.prevented,false);
}
e=event();click.call({href:'https://dev.example/app/joining'},e);
assert.equal(Object.keys(frappe.route_options).length,0);assert.equal(frappe.route_hash,null);
assert.equal(closed,9);
console.log('PASS: ordinary click, stale new-tab flag, query/hash, five modified clicks, external/download links and route-state reset');
