// npm install --prefix tmp/time-marking-ui --no-save --ignore-scripts jsdom@26 jquery@3
// NODE_PATH=./tmp/time-marking-ui/node_modules node --test tests/time_marking_ui.test.cjs
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {JSDOM}=require('jsdom');
const jquery=require('jquery');
const source=fs.readFileSync(path.join(__dirname,'../sr_hrms/page/mark_attendance/mark_attendance.js'),'utf8');
const tick=()=>new Promise(resolve=>setImmediate(resolve));

async function screen({timed=true,override=false,result='Half Day',short=null,multiple=false}={}){
  const dom=new JSDOM('<main id="main"></main>',{url:'https://example.invalid/app/mark-attendance',runScripts:'outside-only'});
  const w=dom.window,$=jquery(w);w.$=$;w.__=x=>x;
  const calls=[],dialogs=[],prompts=[],messages=[];
  const row={employee:'UAT-1',employee_name:'Synthetic employee',employee_code:'UAT-1',department:'HR',shift:'General',
    status:'Not marked',display_status:'Not marked',blocked:null,modified:null,controlled:true,
    policy_actions:['Present','Absent','Half Day','Calculate from times'],time_based_marking:timed,
    allow_result_override:override,manual_in:'2026-11-13 10:00:00',manual_out:'2026-11-13 15:00:00',break_minutes:0};
  const dataRows=multiple?[row,{...row,employee:'UAT-2',employee_name:'Second employee',employee_code:'UAT-2'}]:[row];
  let primary;
  w.frappe={pages:{'mark-attendance':{}},breadcrumbs:{add(){}},
    utils:{escape_html:v=>$('<div>').text(v).html()},
    datetime:{get_today:()=> '2026-11-13',add_days:(date,n)=>new Date(Date.parse(date+'T00:00:00Z')+n*86400000).toISOString().slice(0,10)},
    msgprint:v=>messages.push(v),show_alert(){},confirm:(_text,yes)=>yes(),prompt:(fields,callback)=>prompts.push(callback),
    ui:{make_app_page:()=>({main:$('#main')[0],btn_primary:$('<button>'),set_primary_action:(_label,callback)=>primary=callback,add_inner_button(){}}),
      Dialog:class {constructor(options){this.options=options;this.fields_dict={preview:{$wrapper:$('<div>')}};this.button=$('<button>');dialogs.push(this);}show(){}hide(){}get_primary_btn(){return this.button;}}},
    call:async request=>{
      const {method,args}=typeof request==='string'?{method:request}:request;
      if(method==='sr_hrms.services.attendance_audit.access')return {message:{allowed:false}};
      calls.push({method,args});
      if(method.endsWith('get_rows'))return {message:{rows:dataRows,closed:false}};
      if(args.save){assert.equal(args.quote,'review-token');row.display_status=result;row.calculated_result=result;row.hr_presence='Present';return {message:{saved:1,errors:[]}};}
      return {message:{quote:'review-token',errors:[],preview:[{employee:'UAT-1',employee_name:row.employee_name,
        old:{status:'Not marked'},new:{status:result==='Short Leave'?'Present':result,result,working_hours:5,
        manual_in:args.changes[0].manual_in,manual_out:args.changes[0].manual_out,short_leave:short},
        override:args.changes[0].override_result,reason:args.changes[0].reason}]}};
    }};
  w.eval(source);w.frappe.pages['mark-attendance'].on_page_load({});await tick();
  return {dom,$,calls,dialogs,prompts,messages,primary:()=>primary(),row};
}

test('time-based rows expose presence only and save the reviewed quote',async()=>{
  const s=await screen();const {$}=s;
  assert.deepEqual($('.ma-status option').map((_,e)=>e.value).get(),['','Present','Absent']);
  $('.ma-status').val('Present').trigger('change');
  $('.ma-reason').val('Actual completed work').trigger('input');
  await s.primary();
  assert.match(s.dialogs[0].fields_dict.preview.$wrapper.text(),/Half Day/);
  await s.dialogs[0].options.primary_action();await tick();
  assert.equal(s.calls.find(c=>c.args?.save).args.changes[0].status,'Present');
  assert.match($('#main').text(),/HR presence: Present/);
  assert.match($('#main').text(),/Half Day/);
  s.dom.window.close();
});

test('legacy rows retain Half Day and Calculate from times',async()=>{
  const s=await screen({timed:false});
  assert.ok(s.$('.ma-status option').map((_,e)=>e.value).get().includes('Half Day'));
  assert.ok(s.$('.ma-status option').map((_,e)=>e.value).get().includes('Calculate from times'));
  s.dom.window.close();
});

test('override is separate, explicit and absent unless enabled',async()=>{
  const normal=await screen();assert.equal(normal.$('button').filter((_,e)=>e.textContent==='Override result').length,0);normal.dom.window.close();
  const s=await screen({override:true});
  s.$('button').filter((_,e)=>e.textContent==='Override result').trigger('click');
  s.prompts[0]({status:'Present',reason:'Authorized exceptional paid day'});await tick();
  const request=s.calls.find(c=>c.method.endsWith('review_changes'));
  assert.equal(request.args.changes[0].override_result,1);
  assert.match(s.dialogs[0].fields_dict.preview.$wrapper.text(),/Explicit HR override/);
  s.dom.window.close();
});

test('short-leave preview displays deduction separately from presence',async()=>{
  const s=await screen({result:'Short Leave',short:{deduction_days:.5,paid_days:.25,unpaid_days:.25,status:'Approved'}});
  s.$('.ma-status').val('Present').trigger('change');s.$('.ma-reason').val('UAT').trigger('input');
  await s.primary();
  assert.match(s.dialogs[0].fields_dict.preview.$wrapper.text(),/Short Leave0.5 day deduction \(0.25 paid leave \/ 0.25 unpaid\)/);
  s.dom.window.close();
});

test('bulk Half Day is disabled when a time-based employee is selected',async()=>{
  const s=await screen();s.$('.ma-select').prop('checked',true).trigger('change');
  assert.equal(s.$('.ma-bulk-status option[value="Half Day"]').prop('disabled'),true);
  s.dom.window.close();
});



test('direct row entry reviews and saves without an Edit dialog',async()=>{
 const s=await screen();const $=s.$;
 assert.equal($('.ma-edit').length,0);assert.equal($('.ma-edit-storage[hidden]').length,0);
 $('.ma-status').val('Present').trigger('change');$('.ma-in').val('10:44');$('.ma-out').val('20:40');
 $('.ma-reason').val('Actual work').trigger('input');await s.primary();
 assert.equal(s.dialogs.length,1);assert.match(s.dialogs[0].options.title,/Review/);
 assert.equal(s.calls.at(-1).args.changes[0].manual_out,'2026-11-13 20:40');
 await s.dialogs[0].options.primary_action();assert.equal(s.calls.filter(c=>c.args?.save).length,1);s.dom.window.close();
});
test('inline overnight entry requires explicit next-day choice and supports undo',async()=>{
 const s=await screen();const $=s.$;
 $('.ma-status').val('Present').trigger('change');$('.ma-in').val('10:44');$('.ma-out').val('08:40');
 $('.ma-reason').val('Night work').trigger('input');await s.primary();
 assert.equal(s.dialogs.length,0);assert.match(s.messages.at(-1),/20:40/);
 $('.ma-next-day').prop('checked',true).trigger('change');await s.primary();
 assert.equal(s.calls.at(-1).args.changes[0].manual_out,'2026-11-14 08:40');
 $('.ma-undo').trigger('click');assert.match($('.ma-count').text(),/^0 unsaved/);assert.equal($('.ma-next-day').prop('checked'),false);s.dom.window.close();
});


test('row save saves only that employee and retains other pending row edits',async()=>{
 const s=await screen({multiple:true});const $=s.$;
 const first=$('tbody tr').eq(0),second=$('tbody tr').eq(1);
 for(const tr of [first,second]){tr.find('.ma-status').val('Present').trigger('change');tr.find('.ma-reason').val('Verified work').trigger('input');}
 second.find('.ma-in').val('11:00').trigger('input');
 first.find('.ma-save-row').trigger('click');await tick();
 const reviewed=s.calls.find(c=>c.method.endsWith('review_changes'));
 assert.equal(reviewed.args.changes.length,1);assert.equal(reviewed.args.changes[0].employee,'UAT-1');
 await s.dialogs.at(-1).options.primary_action();await tick();
 assert.equal(s.calls.find(c=>c.args?.save).args.changes.length,1);
 assert.match($('.ma-count').text(),/^1 unsaved/);
 assert.equal($('tbody tr').eq(1).find('.ma-in').val(),'11:00');
 assert.equal($('tbody tr').eq(1).find('.ma-reason').val(),'Verified work');
 $('tbody tr').eq(1).find('.ma-save-row').trigger('click');await tick();
 assert.equal(s.calls.at(-1).args.changes[0].employee,'UAT-2');s.dom.window.close();
});

test('row save explains missing status rather than silently doing nothing',async()=>{
 const s=await screen();s.$('.ma-save-row').trigger('click');
 assert.match(s.messages.at(-1),/Choose Mark as/);assert.equal(s.dialogs.length,0);s.dom.window.close();
});
