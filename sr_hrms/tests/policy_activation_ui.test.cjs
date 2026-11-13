const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

for (const type of ['hr_policy_settings', 'hr_policy_assignment']) {
  function form(role, {dirty=false, status='Draft'}={}) {
    let handlers;
    const buttons = new Map(), calls = [];
    const frm = {
      doc:{status, company:'Test Company'}, is_new:()=>false, is_dirty:()=>dirty,
      dashboard:{set_headline_alert(){}}, toggle_display(){}, reload_doc(){},
      add_custom_button:(label,fn)=>buttons.set(label,fn),
      call:(method,args)=>{calls.push({method,args});return Promise.resolve({});}
    };
    const frappe = {
      user_roles:[role], session:{user:role==='Administrator' ? role : 'test@example.invalid'},
      ui:{form:{on:(_name,events)=>{handlers=events;}}},
      prompt:(fields,callback)=>{
        assert.equal(fields.find(f=>f.fieldname==='reason').reqd,1);
        return callback({reason:'Approved setup'});
      }
    };
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../sr_hrms/doctype',type,type+'.js'),'utf8'),
      {frappe, __:value=>value});
    handlers.refresh(frm);
    return {buttons,calls};
  }
  for (const role of ['HR HRO','Admin HRO','Administrator']) {
    test(`${type}: ${role} can explicitly request flexible activation`, async()=>{
      const {buttons,calls}=form(role);
      await buttons.get('Activate with flexible date')();
      assert.equal(calls[0].method,type==='hr_policy_settings' ? 'activate_policy' : 'activate_assignment');
      assert.equal(calls[0].args.date_override,1);
      assert.equal(calls[0].args.reason,'Approved setup');
    });
  }
  test(`${type}: employee has no flexible activation button`,()=>{
    assert.equal(form('Employee HRO').buttons.has('Activate with flexible date'),false);
  });
  test(`${type}: unsaved edits cannot be activated with override`,()=>{
    assert.equal(form('HR HRO',{dirty:true}).buttons.has('Activate with flexible date'),false);
  });
  test(`${type}: active records cannot be reactivated`,()=>{
    assert.equal(form('HR HRO',{status:'Active'}).buttons.has('Activate with flexible date'),false);
  });
}
