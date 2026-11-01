const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
let calls=0, target;
const prototype={before_show(){calls++;return 'original';}};
const ctx={sr_hrms:{},frappe:{provide(){},views:{ListFactory:{prototype}},
 boot:{hro_user_type:'Employee HRO',hro_employee:'EMP / 1'},route_flags:{},set_route(...args){target=args;}}};
vm.runInNewContext(fs.readFileSync('public/js/hro_scope.js','utf8'),ctx);
const code=fs.readFileSync('public/js/self_service_routes.js','utf8');
vm.runInNewContext(code,ctx);vm.runInNewContext(code,ctx);
for(const route of [['List','Employee'],['List','Employee','List'],['List','Employee','Report']]){
 assert.equal(prototype.before_show.call({route}),false);
 assert.deepEqual(target,['Form','Employee','EMP / 1']);
 assert.equal(ctx.frappe.route_flags.replace_route,true);
}
assert.equal(calls,0);
ctx.frappe.boot.hro_employee=null;
assert.equal(prototype.before_show.call({route:['List','Employee']}),false);
assert.deepEqual(target,['hrms']);
for(const role of ['HR HRO','Admin HRO']){
 ctx.frappe.boot.hro_user_type=role;
 assert.equal(prototype.before_show.call({route:['List','Employee']}),'original');
 assert.equal(ctx.sr_hrms.can_show_task('hr-policy-setup'),true);
 assert.equal(ctx.sr_hrms.can_show_task('manage-users-hro'),role==='Admin HRO');
 assert.equal(ctx.sr_hrms.can_show_task('company/Buopso'),role==='Admin HRO');
 assert.equal(ctx.sr_hrms.can_show_task('leave-allocation'),true);
}
ctx.frappe.boot.hro_user_type='Employee HRO';
assert.equal(prototype.before_show.call({route:['List','Attendance']}),'original');
console.log('PASS: direct list intercepted before metadata; HR list preserved; unlinked fallback; replace-history; admin-only shortcut');
