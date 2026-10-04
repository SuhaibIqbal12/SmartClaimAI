// DOM emulation + real FastAPI TestClient bridge; this is not a physical-browser test.
'use strict';
const {JSDOM} = require('jsdom');
const {spawn} = require('node:child_process');
const {createInterface} = require('node:readline');
const {readFileSync} = require('node:fs');
const {randomUUID} = require('node:crypto');
const assert = require('node:assert/strict');
const bridge = spawn(process.env.SMARTCLAIM_TEST_PYTHON || 'python', ['tests/portal_bridge.py'], {stdio:['pipe','pipe','inherit']});
const pending = new Map(); let sequence = 0, passed = 0;
createInterface({input:bridge.stdout}).on('line', line => {const r=JSON.parse(line);pending.get(r.id)?.(r);pending.delete(r.id);});
bridge.on('exit', code => {if(code && pending.size) {console.error('API bridge failed');process.exitCode=1;}});
function api(path, options={}) {return new Promise(resolve=>{const id=++sequence;pending.set(id,r=>resolve({ok:r.status>=200&&r.status<300,status:r.status,json:async()=>JSON.parse(r.text)}));bridge.stdin.write(JSON.stringify({id,path,...options})+'\n');});}
const dom = new JSDOM(readFileSync('live_demo/portal.html','utf8'), {url:'http://localhost:4177',runScripts:'outside-only'});
dom.window.fetch=api;dom.window.crypto.randomUUID=randomUUID;
const document=dom.window.document;
function submit(id) {document.getElementById(id).dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));}
async function until(predicate) {for(let i=0;i<500;i++){if(predicate())return;await new Promise(r=>setTimeout(r,10));}throw new Error('UI condition timed out: '+document.getElementById('notice').textContent);}
function pass(name){passed++;console.log('PASS '+name);}
(async()=>{
 try {
  dom.window.eval(readFileSync('live_demo/portal.js','utf8'));
  await until(()=>sequence >= 1 && pending.size === 0);
  assert.equal(document.getElementById('loginPanel').hidden,false);pass('unauthenticated UI presents sign-in');
  const login=document.getElementById('loginForm');login.elements.email.value='maya@example.test';login.elements.password.value='DOM-test-password-29';submit('loginForm');
  await until(()=>!document.getElementById('dashboard').hidden);
  assert.match(document.getElementById('policyList').textContent,/H0-44721/);pass('sign-in retrieves real account policies');
  assert.equal(document.getElementById('adminPanel').hidden,true);pass('claimant cannot see operations forms');
  document.querySelector('#policyList button').click();await until(()=>!document.getElementById('claimDetail').hidden);
  assert.match(document.getElementById('storageStatus').textContent,/Saved/);pass('draft creation uses durable API acknowledgement');
  const review=document.getElementById('reviewForm');review.elements.loss_location.value='Pune hall';review.elements.date_of_loss.value='2026-09-17';review.elements.time_of_loss.value='14:30';review.elements.loss_description.value='A pipe burst';review.elements.damage_description.value='Sofa damaged';review.elements.safety_status.value='safe';submit('reviewForm');
  await until(()=>document.getElementById('notice').textContent==='Your corrections were saved.');
  assert.match(document.getElementById('provenanceList').textContent,/claimant provided/);pass('form corrections are validated, persisted and attributed');
  assert.ok(Number(document.getElementById('progress').value)>0);pass('checklist progress comes from server canonical state');
  document.getElementById('backButton').click();await until(()=>!document.getElementById('dashboard').hidden);
  assert.match(document.getElementById('claimList').textContent,/A pipe burst/);pass('claim history survives navigation and reload from API');
  document.querySelector('#claimList button').click();await until(()=>!document.getElementById('claimDetail').hidden);
  assert.equal(document.getElementById('reviewForm').elements.loss_location.value,'Pune hall');pass('reopened claim retains corrected incident facts');
  assert.match(document.getElementById('packetLink').href,/\/api\/claims\/.+\/packet/);pass('packet action targets authorized claim route');
  document.getElementById('signOut').click();await until(()=>!document.getElementById('loginPanel').hidden);
  assert.equal((await api('/api/auth/me')).status,401);pass('sign-out revokes server session');
  login.elements.email.value='admin@example.test';login.elements.password.value='DOM-test-password-29';submit('loginForm');
  await until(()=>!document.getElementById('adminPanel').hidden);
  assert.match(document.getElementById('customerList').textContent,/Maya Singh/);pass('admin sign-in retrieves claimant directory');
  const customer=document.getElementById('customerForm');customer.elements.name.value='Rahul Sharma';customer.elements.email.value='rahul@example.test';customer.elements.password.value='DOM-test-password-29';submit('customerForm');
  await until(()=>document.getElementById('customerList').textContent.includes('Rahul Sharma'));pass('operations form provisions a real claimant account');
  const policy=document.getElementById('policyForm');
  policy.elements.claimant_id.value=[...document.getElementById('customerSelect').options].find(o=>o.textContent==='Rahul Sharma').value;
  policy.elements.policy_number.value='H0-44722';policy.elements.policy_type.value='Homeowners';policy.elements.effective_start.value='2026-01-01';policy.elements.effective_end.value='2026-12-31';submit('policyForm');
  await until(()=>document.getElementById('policyList').textContent.includes('H0-44722'));pass('operations form saves a DB-linked policy');
  document.querySelector('#claimList button').click();await until(()=>!document.getElementById('claimDetail').hidden);
  assert.equal(document.getElementById('reviewForm').hidden,true);assert.equal(document.getElementById('uploadForm').hidden,true);pass('admin claim review hides claimant mutation controls');
  document.getElementById('backButton').click();await until(()=>!document.getElementById('dashboard').hidden);
  const password=document.getElementById('passwordForm');
  password.elements.current_password.value='DOM-test-password-29';password.elements.new_password.value='Changed-DOM-password-45';password.elements.confirmation.value='Does-not-match-456';submit('passwordForm');
  await until(()=>document.getElementById('notice').textContent.includes('must match'));
  assert.equal(document.getElementById('dashboard').hidden,false);pass('password confirmation mismatch preserves the account');
  password.elements.current_password.value='Incorrect-password-45';password.elements.confirmation.value='Changed-DOM-password-45';submit('passwordForm');
  await until(()=>document.getElementById('notice').textContent==='Current password is incorrect');
  assert.equal((await api('/api/auth/me')).status,200);pass('wrong current password does not revoke valid sign-in');
  password.elements.current_password.value='DOM-test-password-29';submit('passwordForm');
  await until(()=>document.getElementById('notice').textContent==='Password changed. Please sign in with your new password.');
  assert.equal((await api('/api/auth/me')).status,401);
  assert.equal(password.elements.new_password.value,'');pass('password change clears forms and revokes the server session');
  login.elements.email.value='admin@example.test';login.elements.password.value='Changed-DOM-password-45';submit('loginForm');
  await until(()=>!document.getElementById('dashboard').hidden);pass('changed password signs in through the normal login form');
  console.log(`${passed} portal integration tests passed; 0 failed`);
 } catch(error){console.error(error);process.exitCode=1;}
 finally {dom.window.close();bridge.stdin.end();}
})();
