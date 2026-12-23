const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
async function screen(roles, owned=false, linked=false) {
  const result={primary:[],inner:[],removed:0,edits:0,routes:[]};
  const node={appendTo(){return this},html(){return this},find(){return this},on(){result.edits++;return this},remove(){result.removed++;return this}};
  const page={main:node,set_primary_action:label=>result.primary.push(label),add_inner_button:label=>result.inner.push(label)};
  const frappe={pages:{'manage-users-hro':{}},boot:{employee_owned_hrms_access:owned},session:{user:'actor'},user:{has_role:r=>roles.includes(r)},utils:{escape_html:String},ui:{make_app_page:()=>page},call:async()=>({message:[{name:'employee@example.test',full_name:'Employee',enabled:1}]}),msgprint:()=>{},set_route:(...r)=>result.routes.push(r)};
  frappe.boot.hrms_change_linked_access=linked;
  node.text=label=>{result.label=label;return node};
  vm.runInNewContext(fs.readFileSync(require('node:path').join(__dirname,'../sr_hrms/page/manage_users_hro/manage_users_hro.js'),'utf8'),{frappe,$:()=>node,__:x=>x});
  frappe.pages['manage-users-hro'].on_page_load({});
  await new Promise(resolve=>setImmediate(resolve));
  return result;
}
test('scoped HRMS Admin can open the employee without editing the shared login',async()=>{
 const r=await screen(['Admin HRO'],false,true);
 assert.equal(r.label,'Open Employee');assert.deepEqual(r.primary,[]);
});
test('HRMS Admin keeps sync but has no global login mutation controls',async()=>{
 const r=await screen(['Admin HRO']);assert.deepEqual(r.primary,[]);assert.equal(r.edits,0);assert.equal(r.removed,1);assert.ok(r.inner.includes('Sync Existing Users'));
});
test('Independent System Manager retains global account controls',async()=>{
 const r=await screen(['Admin HRO','System Manager']);assert.ok(r.primary.includes('Add user'));assert.equal(r.edits,1);assert.equal(r.removed,0);
});
test('Employee-owned access still redirects away from legacy User administration',async()=>{
 const r=await screen(['Admin HRO'],true);assert.equal(r.routes[0][1],'Employee');assert.deepEqual(r.primary,[]);
});
