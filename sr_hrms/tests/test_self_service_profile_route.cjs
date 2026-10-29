const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const ctx={sr_hrms:{},frappe:{provide(){},boot:{hro_user_type:'Employee HRO',hro_employee:'EMP / 1'}}};
vm.runInNewContext(fs.readFileSync('public/js/hro_scope.js','utf8'),ctx);
assert.equal(ctx.sr_hrms.hro_route('employee'),'employee/EMP%20%2F%201');
assert.equal(ctx.sr_hrms.hro_route('employee/OTHER'),'employee/OTHER');
ctx.frappe.boot.hro_user_type='HR HRO';assert.equal(ctx.sr_hrms.hro_route('employee'),'employee');
ctx.frappe.boot.hro_user_type='Employee HRO';ctx.frappe.boot.hro_employee=null;assert.equal(ctx.sr_hrms.hro_route('employee'),'employee');
console.log('Self-service own-profile links and HR routes passed');
