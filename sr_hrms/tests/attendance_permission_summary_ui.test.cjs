const test=require('node:test'),assert=require('node:assert/strict'),fs=require('fs'),path=require('path');
const {JSDOM}=require('jsdom'),jquery=require('jquery');
const source=fs.readFileSync(path.join(__dirname,'../sr_hrms/doctype/attendance_permission_request/attendance_permission_request.js'),'utf8');
function screen(fresh=false){
 const dom=new JSDOM('<main><div id="headline"></div></main>',{runScripts:'outside-only'}),w=dom.window,$=jquery(w);
 const pending=[],buttons=[],actions={},messages=[];let handlers;
 w.__=(s,args=[])=>s.replace(/\{(\d+)\}/g,(_,n)=>args[n]);
 w.frappe={ui:{form:{on:(_,h)=>handlers=h}},msgprint:message=>messages.push(message),call:options=>options.method.endsWith('.request_actions')?Promise.resolve({message:{submit:true}}):new Promise((resolve,reject)=>pending.push({options,resolve,reject}))};
 const frm={doc:{name:fresh?'new-request':'REQ-1',company:'COMPANY-A',employee:'EMP-A',attendance_date:'2026-11-10',permission_type:'Late Arrival',status:'Draft'},
  is_new:()=>fresh,is_dirty:()=>false,$wrapper:$('main'),set_df_property(){},enable_save(){},disable_save(){},
  dashboard:{set_headline_alert:html=>$('#headline').append(`<div class="message">${html}</div>`),clear_headline:()=>$('#headline').empty()},
  call:async()=>{throw Error('Document RPC must not be used for reading summaries/actions')},
  add_custom_button:(name,action)=>{buttons.push(name);actions[name]=action}};
 w.eval(source);
 return {frm,handlers,pending,buttons,actions,messages,$,text:()=>$('#headline').text(),change:(field,value)=>{frm.doc[field]=value;return handlers[field](frm)}};
}
const success=(request,count=2,minutes=180)=>request.resolve({message:{enabled:true,remaining_count:count,remaining_minutes:minutes}});
const tick=()=>new Promise(r=>setImmediate(r));

test('all selection changes fetch current values and immediately clear stale quota',async()=>{
 for(const [field,value] of Object.entries({company:'COMPANY-B',employee:'EMP-B',attendance_date:'2026-12-01',permission_type:'Early Departure'})){
  const s=screen();s.frm.dashboard.set_headline_alert('Old quota');const task=s.change(field,value);
  assert.equal(s.text(),'Checking allowance…');assert.equal(s.pending[0].options.args[field],value);
  assert.equal(s.pending[0].options.method,'sr_hrms.services.attendance_permission.allowance_summary');
  assert(!('docs' in s.pending[0].options.args));success(s.pending[0]);await task;assert.match(s.text(),/2 requests and 180 minutes/);assert.equal(s.$('.message').length,1);
 }
});
test('out-of-order November December January responses cannot overwrite newest selection',async()=>{
 const s=screen();const first=s.change('attendance_date','2026-11-01'),second=s.change('attendance_date','2026-12-01'),third=s.change('attendance_date','2027-01-01');
 success(s.pending[2],2,240);await third;success(s.pending[0],0,0);await first;success(s.pending[1],1,90);await second;
 assert.match(s.text(),/2 requests and 240 minutes/);assert.equal(s.frm.doc.attendance_date,'2027-01-01');
});
test('clearing any required selection clears headline and invalidates pending response',async()=>{
 for(const field of ['company','employee','attendance_date','permission_type']){
  const s=screen();const pending=s.handlers.attendance_date(s.frm);await s.change(field,'');
  assert.equal(s.text(),'');assert.equal(s.pending.length,1);success(s.pending[0]);await pending;assert.equal(s.text(),'');
 }
});
test('request failure shows retry and retry uses latest selection',async()=>{
 const s=screen();const task=s.handlers.attendance_date(s.frm);s.pending[0].reject(new Error('Offline'));await task;
 assert.match(s.text(),/Allowance could not be loaded/);assert.equal(s.$('.ap-quota-retry').length,1);
 s.$('.ap-quota-retry').trigger('click');assert.equal(s.text(),'Checking allowance…');success(s.pending[1],1,60);await tick();
 assert.match(s.text(),/1 requests and 60 minutes/);assert.equal(s.$('.ap-quota-retry').length,0);
});
test('late failure does not replace latest successful result',async()=>{
 const s=screen();const old=s.change('employee','EMP-B'),latest=s.change('employee','EMP-C');
 success(s.pending[1],2,120);await latest;s.pending[0].reject(new Error('Late failure'));await old;assert.match(s.text(),/2 requests and 120 minutes/);
});
test('disabled policy replaces old quota with explicit message',async()=>{
 const s=screen();const task=s.handlers.attendance_date(s.frm);s.pending[0].resolve({message:{enabled:false}});await task;
 assert.match(s.text(),/not enabled/);assert(!s.text().includes('remaining'));
});
test('malformed response cannot display a misleading quota',async()=>{
 const s=screen();const task=s.handlers.attendance_date(s.frm);s.pending[0].resolve({message:{enabled:true}});await task;assert.match(s.text(),/could not be loaded/);
});
test('unsaved draft summary sends selections without saving or reserving requests',async()=>{
 const s=screen(true),before=JSON.stringify(s.frm.doc);const task=s.handlers.refresh(s.frm);success(s.pending[0]);await task;
 assert.equal(s.pending[0].options.args.request_name,undefined);assert.equal(JSON.stringify(s.frm.doc),before);assert.equal(s.pending.length,1);
});
test('summary failure does not suppress existing workflow buttons',async()=>{
 const s=screen();const task=s.handlers.refresh(s.frm);s.pending[0].reject(new Error('Network'));await task;
 assert.deepEqual(s.buttons,['Submit for Approval']);assert.match(s.text(),/Retry/);
});
test('workflow action cannot submit the old saved date while draft changes are unsaved',async()=>{
 const s=screen();const task=s.handlers.refresh(s.frm);success(s.pending[0]);await task;
 s.frm.is_dirty=()=>true;s.frm.doc.attendance_date='2026-12-01';s.actions['Submit for Approval']();
 assert.match(s.messages[0],/Save the draft changes/);assert.equal(s.pending.length,1);
});
