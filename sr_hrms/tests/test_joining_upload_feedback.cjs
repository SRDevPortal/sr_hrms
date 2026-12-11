const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../public/js/joining_portal.js'), 'utf8');
const logic = source.slice(source.indexOf('  async function run(action)'), source.indexOf('  function gate()'));
const build = new Function('root','document','content','FileReader','call','render','notice','initial',
  'let busy=false, app=initial; const clearErrors=()=>{}, showError=e=>notice(e.message,true), showRecovery=()=>{}; const session="synthetic";'+logic+';return {run,uploadDocument,getApp:()=>app};');

function fixture(response) {
  const messages=[], requests=[], feedback=[];
  const card={querySelector:()=>null, appendChild:el=>feedback.push(el)};
  const input={files:[{name:'front.png',size:100}],dataset:{upload:'relative_aadhaar_front'},
    disabled:false,isConnected:true,value:'front.png',closest:()=>card};
  const alreadyDisabled={disabled:true,isConnected:true};
  const attributes={};
  const root={classList:{add(){},remove(){}},querySelectorAll:()=>[input,alreadyDisabled],
    setAttribute:(key,value)=>attributes[key]=value,removeAttribute:key=>delete attributes[key]};
  const document={createElement:()=>({setAttribute(){}})};
  class FileReader {readAsDataURL(){this.result='data:image/png;base64,c3ludGhldGlj';this.onload();}}
  const initial={revision:4,documents:[{code:'relative_aadhaar_front',label:'Family Aadhaar Front',status:'Missing',versions:[]},
    {code:'relative_aadhaar_back',label:'Family Aadhaar Back',status:'Missing',versions:[]}]};
  const call=async(method,args)=>{requests.push({method,args});return response instanceof Error?Promise.reject(response):response;};
  const api=build(root,document,{querySelectorAll:()=>[input]},FileReader,call,()=>{},
    (message,error)=>messages.push({message,error}),initial);
  return {...api,input,alreadyDisabled,attributes,feedback,requests,messages,initial};
}

(async()=>{
  const f=fixture();let release;
  const first=f.run(()=>new Promise(resolve=>release=resolve));
  assert.equal(f.input.disabled,true);assert.equal(f.attributes['aria-busy'],'true');
  let concurrent=false;await f.run(()=>{concurrent=true;});assert.equal(concurrent,false);
  release();await first;assert.equal(f.input.disabled,false);assert.equal(f.alreadyDisabled.disabled,true);
  assert.equal(f.attributes['aria-busy'],undefined);

  for(const response of [new Error('Application changed. Refresh before uploading.'),
    {documents:[{code:'relative_aadhaar_front',status:'Missing',versions:[]}]}]) {
    const f=fixture(response);await f.run(()=>f.uploadDocument(f.input));
    assert.equal(f.getApp(),f.initial);
    assert.match(f.feedback.at(-1).className,/error/);
    assert.match(f.feedback.at(-1).textContent,/Family Aadhaar Front.*not been confirmed/);
    assert.equal(f.input.value,'');assert.equal(f.input.disabled,false);
    assert.equal(f.messages.at(-1).error,true);
  }
  const saved={revision:5,documents:[{code:'relative_aadhaar_front',status:'Uploaded',versions:[{file:'synthetic-file'}]},
    {code:'relative_aadhaar_back',status:'Missing',versions:[]}]};
  const good=fixture(saved);await good.run(()=>good.uploadDocument(good.input));
  assert.equal(good.requests[0].args.code,'relative_aadhaar_front');
  assert.equal(good.requests[0].args.revision,4);assert.equal(good.getApp(),saved);
  assert.equal(good.getApp().documents[1].status,'Missing');
  assert.match(good.feedback.at(-1).textContent,/Saved: front.png.*awaiting HR verification/);
  assert(!good.messages.at(-1).error);
  const large=fixture();large.input.files[0].size=21*1024*1024;
  await large.run(()=>large.uploadDocument(large.input));assert.equal(large.requests.length,0);
  assert.match(large.feedback.at(-1).textContent,/too large/);
  console.log('PASS: upload locking, revision use, per-document success/errors, retry and size feedback');
})().catch(error=>{console.error(error);process.exitCode=1;});
