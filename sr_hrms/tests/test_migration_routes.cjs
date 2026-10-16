const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
let current=['Form','Company HRO','Buopso'],redirected,events=[];
const ctx={document:{},sr_hrms:{},$(){return {on(e,fn){events.push(fn)}}},frappe:{boot:{hro_company:'BUOPSO'},router:{},provide(){},get_route:()=>current,set_route:(...r)=>redirected=r}};
vm.runInNewContext(fs.readFileSync('public/js/attendance_route_compat.js','utf8'),ctx);
assert.equal(JSON.stringify(redirected),JSON.stringify(['Form','Company','BUOPSO']));
for(const [old,next] of [['Employee HRO','Employee'],['Work Location HRO','Branch'],['Holiday List HRO','Holiday List'],['Leave Period HRO','Leave Period'],['Shift Type HRO','Shift Type'],['Designation HRO','Designation'],['Department HRO','Department'],['HR Policy Settings HRO','HR Policy Settings'],['Employee Profile Change Request HRO','Employee Profile Change Request']]){
 current=['Form',old,'stable-id'];events[0]();assert.equal(JSON.stringify(redirected),JSON.stringify(['Form',next,'stable-id']));
}
current=['Form','Employee','HR-EMP-00001'];redirected=null;events[0]();assert.equal(redirected,null);
current=['Form','Absence Settings HRO','Absence Settings HRO'];events[0]();
assert.equal(JSON.stringify(redirected),JSON.stringify(['Form','Absence Settings','Absence Settings']));
vm.runInNewContext(fs.readFileSync('public/js/hro_scope.js','utf8'),ctx);
for(const route of [['List','Employee'],['Form','Branch','stable-id'],['Form','Company','BUOPSO'],['List','Department'],['Form','Payroll Rule','RULE-1'],['hr-home-hro']]){current=route;assert.equal(ctx.sr_hrms.is_hro_route(),true)}
current=['Form','Sales Invoice','INV-1'];assert.equal(ctx.sr_hrms.is_hro_route(),false);
console.log('Migration routes and custom UI scope passed');

current=['List','Employee HRO'];
ctx.frappe.route_options={full_name:['like','%jagmohan%'],employee_code:'EMP-1',status:'Active'};
events[0]();
assert.equal(ctx.frappe.route_options.employee_name[1],'%jagmohan%');
assert.equal(ctx.frappe.route_options.employee_number,'EMP-1');
assert.equal(ctx.frappe.route_options.custom_sr_status,'Active');
assert.equal(ctx.frappe.route_options.full_name,undefined);
console.log('Legacy employee list filters use native field names');
