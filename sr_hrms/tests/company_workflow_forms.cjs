// Frappe dialog contracts. No site connection or production writes.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

(async () => {
  let options = {}, dialog;
  const handlers = {}, buttons = new Map();
  const scope = {
    __: s => s,
    frappe: {
      xcall:async()=>options,
      throw:msg=>{throw new Error(msg);},
      ui:{form:{on:(dt,events)=>{handlers[dt]=events;}},Dialog:class {
        constructor(d){Object.assign(this,d);dialog=this;}
        show(){} hide(){}
        get_value(k){return this.fields.find(f=>f.fieldname===k).default;}
      }},
    },
  };
  for(const file of ['public/js/joining_template.js','sr_hrms/doctype/payroll_rule/payroll_rule.js']){
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,'..',file),'utf8'),scope);
  }
  const frm = {
    doc:{company:'Local',name:'Draft rule',status:'Draft',template_code:'ESI_EMPLOYEE'},
    is_new:()=>false,
    add_custom_button:(title,fn)=>buttons.set(title,fn),
    remove_custom_button:title=>buttons.delete(title),
    set_value:(key,v)=>Object.assign(frm.doc,typeof key==='string'?{[key]:v}:key),
  };
  const payroll = handlers['Payroll Rule'].refresh;
  const joining = handlers['Joining Checklist Template'].refresh;
  await payroll(frm);
  await joining(frm);
  assert.equal(buttons.size,0);
  options = {esi:true,fields:{first_name:'Name',father_name:'Father'},required:['first_name']};
  await payroll(frm);
  buttons.get('ESIC base and rate')();
  const condition = 'esi_eligibility_wages <= 21000';
  for (const [base,expected] of [['Monthly gross','monthly_gross'],['Monthly CTC','(annual_ctc / 12)'],
      ['Basic + Other allowance','(basic + other)']]) {
    for (const rate of [0.75,3.25]) {
      await dialog.primary_action({base,rate,condition,abbr:'OTHER'});
      assert.equal(frm.doc.formula,expected+' * '+rate+' / 100');
      assert.equal(frm.doc.condition_expression,condition);
    }
  }
  await assert.rejects(dialog.primary_action({base:'Basic + Other allowance',abbr:'x + 999',rate:1,condition}));
  await assert.rejects(dialog.primary_action({base:'Monthly CTC',rate:110,condition}));
  frm.doc.status = 'Approved';
  await payroll(frm);
  assert.equal(buttons.size,0);
  await joining(frm);
  buttons.get('Mandatory details')();
  dialog.fields[1].default=1;
  await dialog.primary_action();
  assert.deepEqual(JSON.parse(frm.doc.required_candidate_fields),['first_name','father_name']);
  console.log('Editor gating, three bases, two rates, invalid inputs, approved rule and field picker passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
