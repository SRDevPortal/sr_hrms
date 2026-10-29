const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const source=fs.readFileSync(path.join(__dirname,'../sr_hrms/page/joining/joining.js'),'utf8');
const block=source.slice(source.indexOf('  async function conversion()'),source.indexOf('  wrapper.clear_joining_previews'));
let dialog,fail=false;const requests=[];
class Dialog {
 constructor(opts){this.opts=opts;dialog=this;this.hidden=false;this.choices=[];this.fields_dict={comparison:{$wrapper:{html:html=>{this.html=html;this.choices=[];},find:()=>({toArray:()=>this.choices})}}};}
 show(){}hide(){this.hidden=true;}disable_primary_action(){}enable_primary_action(){}
}
const frappe={ui:{Dialog},msgprint(){},show_alert(){}};
const call=async(method,args)=>{
 if(method==='conversion_preview')return {note:'Preview',matches:[],employee_modified:'2026-10-29 12:00:00',conflicts:[{field:'pan_number',label:'PAN',current:'******234F',candidate:'******234Z'}]};
 requests.push(args);if(fail)throw Error('Duplicate ID');return {name:'APP',revision:2};
};
const conversion=new Function('frappe','call','run','detail','esc','let app={name:"APP",revision:1};'+block+';return conversion;')(frappe,call,fn=>fn(),()=>{},value=>value);
(async()=>{
 const detailStart=source.indexOf('  function detail() {');
 const detailBody=source.slice(detailStart,source.indexOf('    bind();',detailStart))+'\n} return detail;';
 let html='';
 const application={status:'Converted',name:'APP',details:{},events:[],documents:[{code:'pan',label:'PAN',status:'Uploaded',stage:'Approval',versions:[],correction_pending:true}]};
 const detail=new Function('app','overview','host','esc','btn','clearPreviews',detailBody)(application,{manage:true,fields:{}},{html:value=>html=value},value=>value,()=>'',()=>{});
 detail();assert.match(html,/data-command="verify"/);assert.match(html,/data-hr-upload="pan"/);
 application.documents[0].correction_pending=false;detail();assert(!html.includes('data-command="verify"'));
 await conversion();await dialog.opts.primary_action({conversion_mode:'Create new Employee',employee_code:' '});assert.equal(requests.length,0);
 await dialog.opts.primary_action({conversion_mode:'Create new Employee',employee_code:' BUO-007 ',existing_employee:'STALE'});
 assert.equal(requests[0].employee_code,'BUO-007');assert(!('existing_employee' in requests[0]));
 await conversion();const values={conversion_mode:'Link existing Employee',employee_code:'STALE',existing_employee:'EMP-007'};
 await dialog.opts.primary_action(values);assert.equal(requests.length,1);assert.match(dialog.html,/Existing value/);assert.equal(dialog.hidden,false);
 dialog.choices=[{value:'replace',dataset:{mergeField:'pan_number'}}];await dialog.opts.primary_action(values);
 assert.deepEqual(requests[1].overwrite_fields,['pan_number']);assert.equal(requests[1].existing_employee,'EMP-007');assert(!('employee_code' in requests[1]));
 await conversion();await dialog.opts.primary_action(values);await dialog.opts.primary_action(values);assert.deepEqual(requests[2].overwrite_fields,[]);
 await conversion();fail=true;await assert.rejects(dialog.opts.primary_action({conversion_mode:'Create new Employee',employee_code:'DUP'}));assert.equal(dialog.hidden,false);
 console.log('PASS: create/link separation, blank ID, required comparison, explicit field choices and retained dialog on error');
})().catch(error=>{console.error(error);process.exitCode=1;});
