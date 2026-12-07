const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
let calls=0;
const original=function(){calls++;return 'original';};
const prototype={before_show:original};
const ctx={sr_hrms:{},frappe:{provide(){},views:{ListFactory:{prototype}},
 boot:{},route_flags:{},set_route(){throw Error('Native list was redirected');}}};
vm.runInNewContext(fs.readFileSync('public/js/hro_scope.js','utf8'),ctx);
const code=fs.readFileSync('public/js/self_service_routes.js','utf8');
vm.runInNewContext(code,ctx);vm.runInNewContext(code,ctx);
for(const role of ['Employee HRO','HR HRO','Admin HRO',null]){
 for(const employee of ['EMP / 1',null]){
  ctx.frappe.boot={hro_user_type:role,hro_employee:employee};
  for(const route of [['List','Employee'],['List','Employee','Report'],['List','Attendance'],['List','CRM Lead']]){
   assert.equal(prototype.before_show.call({route}),'original');
   assert.equal(prototype.before_show,original);
  }
 }
}
assert.equal(calls,32);
assert.deepEqual(ctx.frappe.route_flags,{});
console.log('PASS: all native list routes preserved across 4 roles and linked/unlinked identity');
