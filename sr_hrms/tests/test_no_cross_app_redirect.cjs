const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const source=fs.readFileSync('public/js/hrms_entry.js','utf8');
let count=0;
for(const role of ['Employee HRO','HR HRO','Admin HRO',null]){
 for(const company of ['Test Company',null]){
  for(const [route,expected] of [
   [['Workspaces','HR'],null],[['hr'],null],[['Workspaces','Home'],null],
   [['Workspaces','Selling'],null],[['wa-chat-hub'],null],[['crm'],null],
   [['List','Employee'],null],[['hrms'],null],[['hr-home-hro'],'hrms'],
   [['Workspaces','HR Home HRO'],'hrms']]){
   let target=null,change;
   vm.runInNewContext(source,{
    frappe:{boot:{hro_company:company,hro_user_type:role},get_route:()=>route,
     router:{slug:s=>s.toLowerCase().replaceAll(' ','-'),on:(event,fn)=>{change=fn;}},
     set_route:r=>{target=r;}},
    document:{body:{classList:{remove(){}}},querySelectorAll:()=>[]},
    MutationObserver:class{observe(){}},$:fn=>fn()
   });
   assert.equal(target,expected);
   target=null;change();assert.equal(target,expected);count++;
  }
 }
}
console.log(`PASS: ${count} role/company/route combinations on load and repeated navigation`);
