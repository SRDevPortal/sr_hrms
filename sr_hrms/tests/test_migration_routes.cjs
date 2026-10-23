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

// Missing legacy metadata must be translated before Frappe resolves a page.
let resolved;
const early = {
 document: {}, URL, URLSearchParams,
 window: {location: {href:'http://localhost/app/employee-hro?full_name=test',search:'?full_name=test'},
 history:{state:null,replaceState(_state,_title,url){this.url=String(url);}}},
 $(){return {on(){}}},
 frappe:{boot:{hro_company:'BUOPSO'},get_route:()=>[],set_route(){},
 router:{convert_to_standard_route(route){resolved=route; return route;}}}
};
vm.runInNewContext(fs.readFileSync('public/js/attendance_route_compat.js','utf8'),early);
early.frappe.router.convert_to_standard_route(['employee-hro']);
assert.equal(resolved[0],'employee');
assert.equal(early.frappe.route_options.employee_name,'test');
assert.equal(early.window.history.url,'http://localhost/app/employee?employee_name=test');
early.frappe.router.convert_to_standard_route(['salary-slip-hro','SLIP-1']);
assert.equal(JSON.stringify(resolved),JSON.stringify(['salary-slip','SLIP-1']));
early.frappe.router.convert_to_standard_route(['sales-invoice','INV-1']);
assert.equal(JSON.stringify(resolved),JSON.stringify(['sales-invoice','INV-1']));
console.log('Legacy links resolve before missing-page handling; filters and unrelated routes preserved');

// DOM ready can fire before Frappe has resolved its first route.
let entryRoute=null, entryRedirect=null;
vm.runInNewContext(fs.readFileSync('public/js/hrms_entry.js','utf8'),{
 document:{body:{}},MutationObserver:class {observe(){}},requestAnimationFrame(fn){fn()},
 $(fn){fn()},frappe:{boot:{},get_route:()=>entryRoute,set_route:r=>entryRedirect=r,
 router:{on(_event,fn){this.change=fn},slug:s=>s.toLowerCase().replaceAll(' ','-')}}
});
assert.equal(entryRedirect,null);
console.log('HRMS entry tolerates an unresolved initial route');

let shown=0, raceRoute=['Form','Employee','new-employee'];
class Workspace {show(){shown++;}}
const race={document:{body:{classList:{remove(){}}},querySelectorAll:()=>[]},
 MutationObserver:class{observe(){}},requestAnimationFrame(fn){fn()},$(fn){fn()},
 frappe:{boot:{hro_company:'BUOPSO'},views:{Workspace},get_route:()=>raceRoute,
 router:{on(){},slug:s=>s},set_route(){}}};
vm.runInNewContext(fs.readFileSync('public/js/hrms_entry.js','utf8'),race);
new Workspace().show();assert.equal(shown,0);
raceRoute=['Workspaces','HRMS'];new Workspace().show();assert.equal(shown,1);
raceRoute=['Workspaces','Home'];new Workspace().show();assert.equal(shown,2);
console.log('Deferred workspace rendering cannot overwrite a form; HRMS and ERP workspaces remain available');
early.frappe.router.convert_to_standard_route(['mark-attendance-hro']);
assert.equal(resolved[0], 'mark-attendance');
assert.equal(ctx.sr_hrms.hro_route('mark-attendance-hro'), 'mark-attendance');
console.log('Legacy attendance page resolves to clean URL');

for (const [route, boot, expected] of [
 [['Workspaces','HR'], {hro_company:'SRIAAS',hro_user_type:'Admin HRO'}, 'hrms'],
 [['hr'], {hro_company:'SRIAAS',hro_user_type:'Employee HRO'}, 'hrms'],
 [['Workspaces','Home'], {hro_company:'SRIAAS',hro_user_type:'Admin HRO'}, null],
 [['Workspaces','HR'], {}, null],
 [['Workspaces','HRMS'], {hro_company:'SRIAAS',hro_user_type:'HR HRO'}, null],
]) {
 let destination=null;
 vm.runInNewContext(fs.readFileSync('public/js/hrms_entry.js','utf8'), {
  document:{body:{classList:{remove(){}}},querySelectorAll:()=>[]},
  MutationObserver:class{observe(){}},requestAnimationFrame(fn){fn()},$(fn){fn()},
  frappe:{boot,get_route:()=>route,set_route:r=>destination=r,
   router:{on(){},slug:s=>s.toLowerCase().replaceAll(' ','-')}}
 });
 assert.equal(destination,expected);
}
console.log('HR entry opens custom HRMS; ERP Home and unrelated users retain their routes');
