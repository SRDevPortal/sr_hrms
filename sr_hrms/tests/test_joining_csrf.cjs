const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../public/js/joining_portal.js'), 'utf8');
async function check(csrf, rejected = false) {
  const handlers = {}, calls = [], message = {};
  const button = {addEventListener: (_, fn) => { handlers.send = fn; }};
  const content = {innerHTML: '', querySelectorAll:()=>[], querySelector: selector => selector === '#request-code' ? button : ['#join-action-message','#resume-session'].includes(selector) ? null : {}};
  const root = {addEventListener(){},classList: {add() {}, remove() {}}, setAttribute() {}, removeAttribute() {}, querySelectorAll:()=>[], querySelector: selector => selector === '#join-content' ? content : message};
  const context = {
    AbortController,setTimeout,clearTimeout,setInterval:()=>0,window:{addEventListener(){}},DOMParser:class{parseFromString(){return {querySelector:()=>null};}},
    document: {querySelector: selector => selector === '#joining-portal' ? root : {content: csrf}},
    location: {hash: '#synthetic-invitation', pathname: '/join'}, history: {replaceState() {}},
    fetch: async (url, options) => {calls.push({url, options}); return rejected ? {ok:false, text:async()=>'',json:async()=>({exc_type:'CSRFTokenError'})} : {ok: true, json: async () => ({message: {message: 'Verification requested'}})};}
  };
  vm.runInNewContext(source, context);
  await handlers.send();
  assert.equal(calls.length, 2);
  assert.equal(calls[0].options.headers['X-Frappe-CSRF-Token'], csrf);
  assert.equal(calls[0].options.credentials, 'same-origin');
  assert.equal(JSON.parse(calls[0].options.body).token, 'synthetic-invitation');
  assert.equal(message.textContent, rejected ? 'Your browser session changed. Reopen the original joining email link and try again.' : 'Verification requested');
}
(async () => {
  await check('existing-erp-session-token');
  await check('fresh-guest-session-token');
  await check('expired-session-token', true);
  console.log('Joining OTP sends the rendered CSRF token for existing and fresh sessions.');
})().catch(error => {console.error(error);process.exitCode = 1;});
