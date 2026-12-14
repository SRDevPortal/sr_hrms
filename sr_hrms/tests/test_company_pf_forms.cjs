const fs = require('fs'), vm = require('vm'), assert = require('node:assert/strict');
const handlers = [], buttons = new Map();
let newDoc, request, html = '';
const context = {__:(s,args=[])=>s.replace('{0}',args[0]), frappe:{
    session:{user:'hr@example.invalid'},user:{has_role:r=>r==='HR HRO'},
    ui:{form:{handlers:{},on:(dt,h)=>handlers.push([dt,h])}},
    new_doc:(dt,values)=>{newDoc={dt,values};},set_route(){},
    call:async args=>{request=args;return {message:{employee_source:'Configured Company PF Policy',employer_source:'Approved rules',policies:[{name:'<unsafe>',side:'Employee',configured:true,rate:10}]}};},
    utils:{escape_html:s=>s.replaceAll('<','&lt;').replaceAll('>','&gt;')}
}};
vm.runInNewContext(fs.readFileSync('sr_hrms/doctype/company_payroll_settings/company_payroll_settings.js','utf8'),context);
for(const [,h] of handlers)h.refresh?.({doc:{company:'Company A'},is_new:()=>false,add_custom_button:(s,fn)=>buttons.set(s,fn)});
assert(buttons.has('View PF Policies'));
assert(buttons.has('View ESIC Policies'));
buttons.get('View ESIC Policies')();
assert.equal(context.frappe.route_options.company,'Company A');
assert.deepEqual(Array.from(context.frappe.route_options.template_code[1]),['ESI_EMPLOYEE','ESI_EMPLOYER']);
buttons.get('Create Employee PF Policy')();
assert.equal(newDoc.values.company,'Company A');assert.equal(newDoc.values.pf_configurable_policy,1);
assert.equal(newDoc.values.affects_net_pay,1);assert.equal(newDoc.values.affects_ctc,0);
buttons.get('Create Employer PF Policy')();
assert.equal(newDoc.values.affects_net_pay,0);assert.equal(newDoc.values.affects_ctc,1);
vm.runInNewContext(fs.readFileSync('public/js/native_salary_structure_assignment_form.js','utf8'),context);
(async()=>{
 const frm={is_new:()=>false,doc:{employee:'E1',salary_structure:'S1',from_date:'2026-11-01',pf_override_method:'Company Rule'},fields_dict:{company_pf_summary:{$wrapper:{html:s=>html=s,empty:()=>html=''}}}};
 await context.render_company_pf_summary(frm);
 assert.equal(request.args.employee,'E1');assert(html.includes('Configured Company PF Policy'));assert(html.includes('&lt;unsafe&gt;'));assert(!html.includes('<unsafe>'));
 frm.doc.employee=null;await context.render_company_pf_summary(frm);assert.equal(html,'');
 const missing={employee_source:'Company Rule',policies:[],has_payroll_profile:false,has_employee_pf_component:false};
 let summary=context.salary_pf_summary_html(missing,{pf_override_method:'Company Rule',manage_payroll_profile:0});
 assert(summary.includes('(Basic + HRA) x 12%'));assert(summary.includes('Payroll profile missing'));
 assert(summary.includes('Add an Employee PF'));assert(summary.includes('No employer PF rule linked'));
 summary=context.salary_pf_summary_html(missing,{pf_override_method:'Not Applicable',manage_payroll_profile:1});
 assert(summary.includes('No employee PF deduction'));assert(!summary.includes('Add an Employee PF'));
 summary=context.salary_pf_summary_html(missing,{pf_override_method:'Percentage of Basic',pf_override_rate:8,pf_override_wage_limit:15000});
 assert(summary.includes('Basic x 8%'));assert(summary.includes('15000'));
 summary=context.salary_pf_summary_html(missing,{pf_override_method:'Fixed Employee Contribution',pf_override_amount:1800});
 assert(summary.includes('Fixed monthly amount: 1800'));
 const configured={policies:[{side:'Employee',configured:true,base:'basic + other',rate:12,maximum:3000},{side:'Employer',configured:true,base:'basic + other',rate:12,maximum:3000}]};
 for (const optIn of [false,true]) for (const saved of [false,true]) {
   const f={...frm,doc:{...frm.doc,employee:'E1',pf_share_method:'Percentage'},is_new:()=>!saved,
     set_value:async function(k,v){this.doc[k]=v;}};
   context.frappe.call=async()=>({message:{...configured,pf_cost_sharing_default:optIn?'Approved company rules':'Use existing setup'}});
   await context.render_company_pf_summary(f);
   assert.equal(f.doc.pf_share_method,optIn&&!saved?'Approved company rules':'Percentage');
 }
 const legacyRule={policies:[{side:'Employee',configured:false,method:'Formula',formula:'basic * 0.07',maximum:3000}]};
 const legacySummary=context.salary_pf_summary_html(legacyRule,{pf_override_method:'Company Rule'});
 assert(legacySummary.includes('Legacy preset: (Basic + HRA) x 12%'));
 assert(legacySummary.includes('monthly cap 3000'));
 assert(legacySummary.includes('not the formula shown in the linked rule'));
 const incomplete=context.statutory_configuration_html({esi_policies:[{name:'ESI-MISSING',side:'Employer',eligibility_configured:false}]},{from_date:'2026-11-01'});
 assert(incomplete.includes('eligibility is missing'));
 const explicit=context.statutory_configuration_html({esi_policies:[{name:'ESI-OK',side:'Employee',eligibility_configured:true,eligibility:'esi_eligibility_wages <= 21000'}]},{from_date:'2026-11-01'});
 assert(!explicit.includes('eligibility is missing'));
 const approved=context.salary_pf_summary_html(configured,{pf_cost_mode:'Both shares from salary',pf_share_method:'Approved company rules'});
 assert(approved.includes('basic + other'));assert(approved.includes('3000'));assert(!approved.includes('Basic + HRA'));
 let resolve;
 context.frappe.call=()=>new Promise(done=>resolve=done);
 frm.doc.employee='E1';const pending=context.render_company_pf_summary(frm);
 frm.doc.employee=null;await context.render_company_pf_summary(frm);
 resolve({message:missing});await pending;assert.equal(html,'');
 console.log('PASS: PF HR shortcuts, company scope, separate accounting defaults, preview and HTML escaping');
})().catch(e=>{console.error(e);process.exitCode=1;});
