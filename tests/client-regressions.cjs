// Controlled browser primitives; no real devices or network.
const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const src=fs.readFileSync(path.join(__dirname,'../live_demo/app.js'),'utf8').replace(/\ncreateSession\(true\);\s*$/,'\n');
function env(){
 const elements=new Map(), sockets=[], sources=[], storage=new Map();let counter=0;
 const el=()=>({textContent:'',className:'',hidden:false,style:{},dataset:{},classList:{add(){},remove(){}},querySelector(){return el()},querySelectorAll(){return[]},addEventListener(){},focus(){},showModal(){},close(){},getTracks(){return[]}});
 class WS{static OPEN=1;constructor(url){this.url=url;this.readyState=0;sockets.push(this);setImmediate(()=>{if(this.closed)return;this.readyState=1;this.onmessage?.({data:JSON.stringify({type:'ready',session_id:new URL(url).searchParams.get('session_id')})})})}send(x){this.sent??=[];this.sent.push(JSON.parse(x))}close(){this.closed=true;this.readyState=3;this.onclose?.()}}
 class Audio{constructor(){this.currentTime=10;this.destination={}}async resume(){}createBuffer(c,n,r){return {duration:n/r,getChannelData(){return new Float32Array(n)}}}createBufferSource(){const x={stopped:false,connect(){},start(at){this.startAt=at},stop(){this.stopped=true}};sources.push(x);return x}}
 const ctx=vm.createContext({console,crypto,document:{querySelector(k){if(!elements.has(k))elements.set(k,el());return elements.get(k)}},window:{location:{protocol:'http:',origin:'http://127.0.0.1:4188'},AudioContext:Audio,addEventListener(){},setInterval(){return 1},clearInterval(){}},sessionStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},navigator:{},WebSocket:WS,AudioContext:Audio,fetch:async url=>({ok:true,json:async()=>url.endsWith('/health')?{}:{session_id:'session-'+(++counter),has_api_key:true,state:{session_id:'session-'+counter,transcript:[],tool_activity:[]}}}),setTimeout,clearTimeout,atob:s=>Buffer.from(s,'base64').toString('binary'),btoa:s=>Buffer.from(s,'binary').toString('base64')});
 vm.runInContext(src,ctx);vm.runInContext('state={...emptyState};sessionId="initial";',ctx);return {ctx,sockets,sources,elements,run:x=>vm.runInContext(x,ctx)};
}
const tests=[];const test=(name,fn)=>tests.push([name,fn]);
test('new intake closes original socket and rejects late messages',async()=>{const e=env();await e.run('connectLive()');const old=e.sockets[0];await e.run('createSession(false)');old.onmessage({data:JSON.stringify({type:'transcript',session_id:'initial',id:'late',speaker:'Claimant',text:'Old claim'})});await e.run('sendClaimantTurn("Second claimant")');assert(old.closed);assert.equal(e.sockets.length,2);assert.equal(e.run('state.transcript.length'),1);assert.equal(old.sent,undefined);});
test('concurrent connects share a socket',async()=>{const e=env();await Promise.all([e.run('connectLive()'),e.run('connectLive()')]);assert.equal(e.sockets.length,1);e.run('disconnectLive()');});
test('reconnect uses the same claim session',async()=>{const e=env();await e.run('connectLive()');e.run('stopLiveVoice()');await e.run('connectLive()');assert.equal(e.sockets[0].url,e.sockets[1].url);e.run('disconnectLive()');});
test('interruption stops all scheduled audio',async()=>{const e=env();await e.run('connectLive()');e.run('playPcm24(btoa("\\0\\0".repeat(24000)));playPcm24(btoa("\\0\\0".repeat(24000)))');e.sockets[0].onmessage({data:JSON.stringify({type:'interrupted',session_id:'initial'})});assert.equal(e.sources.filter(x=>x.stopped).length,2);e.run('disconnectLive()');});
test('reset stops queued speech',async()=>{const e=env();e.run('playPcm24(btoa("\\0\\0".repeat(24000)))');await e.run('createSession(false)');assert(e.sources[0].stopped);});
test('typed interruption stops playback before sending the new turn',async()=>{
 const e=env();await e.run('connectLive()');
 e.run('playPcm24(btoa("\\0\\0".repeat(24000)))');
 const socket=e.sockets[0],send=socket.send.bind(socket);
 socket.send=message=>{assert(e.sources[0].stopped);send(message)};
 await e.run('sendClaimantTurn("Stop, please wait.")');
 assert.equal(socket.sent.at(-1).text,'Stop, please wait.');e.run('disconnectLive()');
});
test('disconnect releases microphone and camera',async()=>{const e=env();await e.run('connectLive()');e.run('let stopped=0;isRecording=true;audioStream={getTracks:()=>[{stop(){stopped++}}]};cameraStream={getTracks:()=>[{stop(){stopped++}}]};');e.sockets[0].close();assert.equal(e.run('stopped'),2);assert.equal(e.run('isRecording'),false);assert.equal(e.run('cameraStream'),null);});
test('state merge preserves final turns not yet in snapshot',()=>{const e=env();assert.equal(e.run('mergeTranscript([{id:"1",speaker:"Agent",text:"Earlier reply"}],[{id:"2",speaker:"Claimant",text:"Correction",streaming:false}]).length'),2);});
test('short answers are distinct; repeated final ID is idempotent',()=>{const e=env();e.run('upsertStreamingTurn("Claimant","No injuries",true,"a");upsertStreamingTurn("Claimant","No",true,"b");upsertStreamingTurn("Claimant","No",true,"b")');assert.equal(e.run('state.transcript.length'),2);});
test('finished and failed tools clear writing indicator',()=>{const e=env();for(const phase of ['done','error','cancelled']){e.run(`state={...emptyState,tool_activity:[{id:"1",name:"sync_claim_packet",phase:"${phase}"}]};setWriting(true);renderTeam()`);assert.equal(e.run('writing'),false);}});
test('workflow errors release busy state',async()=>{const e=env();await e.run('connectLive()');e.run('processing=true;render()');e.sockets[0].onmessage({data:JSON.stringify({type:'error',session_id:'initial',message:'Workflow failed'})});assert.equal(e.run('writing'),false);e.run('disconnectLive()');});
test('available documents remain unchecked and are labeled',()=>{const e=env();e.run('state={...emptyState,documents:[{item:"Photo",status:"available",already_provided:false}]};renderNeeded()');assert(e.elements.get('#neededList').innerHTML.includes('Photo — available'));assert(!e.elements.get('#neededList').innerHTML.includes('class="done"'));});
test('unconfirmed camera capture is labeled even without a description',()=>{const e=env();e.run('state={...emptyState,evidence_photos:[{id:"p",caption:"Wall",data_url:"data:image/jpeg;base64,AA==",confirmed:false}]};renderPinboard()');assert(e.elements.get('#pinboard').innerHTML.includes('Claim not confirmed by this image'));});
test('camera activation and stop send explicit mode changes',async()=>{
 const e=env();e.run('let tracksStopped=0;let deviceEnded;const videoTrack={stop(){tracksStopped++},addEventListener(name,fn){if(name==="ended")deviceEnded=fn}};navigator.mediaDevices={getUserMedia:async()=>({getTracks:()=>[videoTrack],getVideoTracks:()=>[videoTrack]})}');
 await e.run('startCamera()');assert.deepEqual(e.sockets[0].sent,[{type:'camera_state',enabled:true}]);
 e.run('stopCamera()');assert.deepEqual(e.sockets[0].sent.at(-1),{type:'camera_state',enabled:false});assert.equal(e.run('tracksStopped'),1);e.run('disconnectLive()');
});
test('camera device ending turns mode off',async()=>{
 const e=env();e.run('let deviceEnded;const videoTrack={stop(){},addEventListener(name,fn){if(name==="ended")deviceEnded=fn}};navigator.mediaDevices={getUserMedia:async()=>({getTracks:()=>[videoTrack],getVideoTracks:()=>[videoTrack]})}');
 await e.run('startCamera()');e.run('deviceEnded()');assert.deepEqual(e.sockets[0].sent.at(-1),{type:'camera_state',enabled:false});assert.equal(e.run('cameraStream'),null);e.run('disconnectLive()');
});
test('denied camera does not announce camera on',async()=>{
 const e=env();e.run('navigator.mediaDevices={getUserMedia:async()=>{throw new Error("Permission denied")}}');
 await e.run('startCamera()');assert.equal(e.sockets[0].sent,undefined);assert.equal(e.run('cameraStream'),null);e.run('disconnectLive()');
});
test('avatar messages use video playback and interruption resets it',async()=>{
 const e=env();e.run('let avatarCalls=[];window.claimAvatar={supported:true,connecting(){},configure(){},append(data){avatarCalls.push(data)},finishTurn(){avatarCalls.push("done")},interrupt(){avatarCalls.push("interrupt")},reset(){avatarCalls.push("reset")}}');
 await e.run('connectLive()');const ws=e.sockets[0];
 for(const m of [{type:'avatar_video',data:'VIDEO'},{type:'turn_complete'},{type:'interrupted'}])ws.onmessage({data:JSON.stringify({...m,session_id:'initial'})});
 assert.equal(e.run('avatarCalls.join(",")'),'VIDEO,done,interrupt');assert.equal(e.sources.length,0);
 e.run('disconnectLive()');assert.equal(e.run('avatarCalls.at(-1)'),'reset');
});
test('unsupported avatar browser keeps the original voice connection',async()=>{
 const e=env();e.run('window.claimAvatar={supported:false,connecting(){},interrupt(){},reset(){}}');
 await e.run('connectLive()');assert.equal(new URL(e.sockets[0].url).searchParams.get('avatar'),'off');e.run('disconnectLive()');
});

test('replayed media event ID is played only once', async()=>{
 const e=env();await e.run('connectLive()');const ws=e.sockets[0];
 const payload={type:'audio',session_id:'initial',event_id:'audio-1',data:Buffer.alloc(20).toString('base64')};
 ws.onmessage({data:JSON.stringify(payload)});ws.onmessage({data:JSON.stringify(payload)});
 assert.equal(e.sources.length,1);
 ws.onmessage({data:JSON.stringify({...payload,event_id:'audio-2'})});
 assert.equal(e.sources.length,2); // identical bytes with a new ID can be legitimate silence
 e.run('disconnectLive()');
});
test('stale backend sequence cannot overwrite a correction',()=>{
 const e=env();e.run('applyServerState({session_id:"initial",sequence:9,fields:{date:{value:"October 1"}},transcript:[]});applyServerState({session_id:"initial",sequence:8,fields:{date:{value:"September 30"}},transcript:[]})');
 assert.equal(e.run('state.fields.date.value'),'October 1');
});
test('late partial transcript cannot reopen a finalized turn',()=>{
 const e=env();e.run('upsertStreamingTurn("Claimant","No injuries",true,"turn");upsertStreamingTurn("Claimant","No",false,"turn")');
 assert.equal(e.run('state.transcript[0].text'),'No injuries');assert.equal(e.run('state.transcript[0].streaming'),false);
});
test('late microphone permission after reset releases old device',async()=>{
 const e=env();e.run('let grant,requestStarted;let requested=new Promise(r=>requestStarted=r);let stopped=0;navigator.mediaDevices={getUserMedia:()=>{requestStarted();return new Promise(r=>grant=r)}}');
 const pending=e.run('startLiveVoice()');await e.run('requested');e.run('disconnectLive();grant({getTracks:()=>[{stop(){stopped++}}]})');await pending;
 assert.equal(e.run('stopped'),1);assert.equal(e.run('isRecording'),false);assert.equal(e.run('audioStream'),null);
});
test('late camera permission after reset cannot reactivate camera',async()=>{
 const e=env();e.run('let grant,requestStarted;let requested=new Promise(r=>requestStarted=r);let stopped=0;navigator.mediaDevices={getUserMedia:()=>{requestStarted();return new Promise(r=>grant=r)}}');
 const pending=e.run('startCamera()');await e.run('requested');e.run('disconnectLive();grant({getTracks:()=>[{stop(){stopped++}}]})');await pending;
 assert.equal(e.run('stopped'),1);assert.equal(e.run('cameraStream'),null);
});
test('microphone uses AudioWorklet and disconnect cleans its port',async()=>{
 const e=env();e.run(`let stopped=0,portClosed=0,modules=0;let micEnded;
 navigator.mediaDevices={getUserMedia:async()=>({getTracks:()=>[{stop(){stopped++}}],getAudioTracks:()=>[{addEventListener(n,f){micEnded=f}}]})};
 AudioContext.prototype.audioWorklet={addModule:async()=>{modules++}};
 AudioContext.prototype.createMediaStreamSource=()=>({connect(){},disconnect(){}});
 window.AudioWorkletNode=globalThis.AudioWorkletNode=class{constructor(){this.port={postMessage(){},close(){portClosed++}}}connect(){}disconnect(){}};`);
 await e.run('startLiveVoice()');assert.equal(e.run('isRecording'),true);assert.equal(e.run('modules'),1);
 e.run('inputProcessor.port.onmessage({data:new ArrayBuffer(2048)})');assert.equal(e.sockets[0].sent.at(-1).type,'audio');
 e.run('disconnectLive()');assert.equal(e.run('stopped'),1);assert.equal(e.run('portClosed'),1);assert.equal(e.run('isRecording'),false);
});
test('worklet initialization failure releases microphone and offers typing',async()=>{
 const e=env();e.run(`let stopped=0;navigator.mediaDevices={getUserMedia:async()=>({getTracks:()=>[{stop(){stopped++}}]})};
 AudioContext.prototype.audioWorklet={addModule:async()=>{throw new Error('private error')}};
 AudioContext.prototype.createMediaStreamSource=()=>({connect(){},disconnect(){}});window.AudioWorkletNode=class{};`);
 await e.run('startLiveVoice()');assert.equal(e.run('stopped'),1);assert.equal(e.run('isRecording'),false);
 assert(!e.run('JSON.stringify(state.transcript)').includes('private error'));e.run('disconnectLive()');
});
test('failed photo analysis changes the pinboard without changing image ID',()=>{
 const e=env();e.run('state={...emptyState,evidence_photos:[{id:"one",caption:"Pending",analysis_status:"processing",data_url:"data:image/jpeg;base64,AA==",confirmed:false}]};renderPinboard();state.evidence_photos[0].analysis_status="failed";state.evidence_photos[0].caption="Original retained";renderPinboard()');
 const html=e.elements.get('#pinboard').innerHTML;assert(html.includes('Retry analysis'));assert(html.includes('Original retained'));assert(html.includes('Authenticity not verified'));
});
test('quota connection failure does not auto-reconnect into a retry loop',async()=>{
 const e=env();await e.run('connectLive()');const ws=e.sockets[0];
 ws.onmessage({data:JSON.stringify({type:'error',scope:'connection',code:'provider_quota',session_id:'initial',message:'Please try again shortly.'})});ws.close();
 assert.equal(e.run('reconnectTimer'),null);assert.equal(e.sockets.length,1);e.run('disconnectLive()');
});

test('repeated short typed answers have distinct IDs',async()=>{
 const e=env();await e.run('sendClaimantTurn("No")');await e.run('sendClaimantTurn("No")');
 const sent=e.sockets[0].sent;assert.equal(sent.length,2);assert.notEqual(sent[0].id,sent[1].id);e.run('disconnectLive()');
});
test('unacknowledged typed turn is retried with its original ID on reconnect',async()=>{
 const e=env();await e.run('sendClaimantTurn("October 1")');const first=e.sockets[0].sent[0];e.run('disconnectLive()');await e.run('connectLive()');
 assert.equal(e.sockets[1].sent[0].id,first.id);assert.equal(e.sockets[1].sent[0].text,first.text);e.run('disconnectLive()');
});
test('server acknowledgement removes a queued typed turn',async()=>{
 const e=env();await e.run('sendClaimantTurn("October 1")');const message=e.sockets[0].sent[0];
 e.sockets[0].onmessage({data:JSON.stringify({type:'transcript',session_id:'initial',id:message.id,speaker:'Claimant',text:message.text,final:true})});
 assert.equal(e.run('pendingTyped.size'),0);e.run('disconnectLive()');
});
test('connection failure restores typed input even when socket generation changes',async()=>{
 const e=env();e.run('connectLive=()=>{generation++;return Promise.reject(new Error("Connection interrupted"))}');
 await e.run('sendClaimantTurn("My name is Maya")');assert.equal(e.elements.get('#textInput').value,'My name is Maya');
});

test('typed mode records through HTTP when Live cannot connect',async()=>{
 const e=env();e.run(`connectLive=()=>Promise.reject(new Error('Live unavailable'));fetch=async()=>({ok:true,json:async()=>({state:{session_id:'initial',sequence:1,transcript:[{id:'typed',speaker:'Claimant',text:'Maya'}],tool_activity:[]}})})`);
 await e.run('sendClaimantTurn("Maya")');assert.equal(e.run('state.transcript[0].text'),'Maya');assert.equal(e.elements.get('#callStatus').textContent,'Text mode');
});
test('incident time and damage are visible in existing notebook',()=>{
 const e=env();e.run('state={...emptyState,fields:{incidentTime:{status:"complete",value:"10:40 AM"},damage:{status:"complete",value:"Sofa soaked"}}};renderNotes()');
 const html=e.elements.get('#notes').innerHTML;assert(html.includes('10:40 AM'));assert(html.includes('Sofa soaked'));
});
test('lost HTTP response retries the same typed turn identifier',async()=>{
 const e=env();e.run(`let requests=[];connectLive=()=>Promise.reject(new Error('Live unavailable'));
 fetch=async(url,options)=>{requests.push(JSON.parse(options.body));if(requests.length===1)throw new Error('Response lost');return {ok:true,json:async()=>({state:{session_id:'initial',sequence:1,transcript:[],tool_activity:[]}})}}`);
 await e.run('sendClaimantTurn("Maya")');await e.run('sendClaimantTurn("Maya")');
 assert.equal(e.run('requests.length'),2);assert.equal(e.run('requests[0].id'),e.run('requests[1].id'));
});
test('HTTP fallback completion clears the processing indicator',async()=>{
 const e=env();e.run(`processing=true;connectLive=()=>Promise.reject(new Error('Live unavailable'));fetch=async()=>({ok:true,json:async()=>({state:{session_id:'initial',sequence:1,transcript:[],tool_activity:[]}})})`);
 await e.run('sendClaimantTurn("Maya")');assert.equal(e.run('processing'),false);assert.equal(e.run('writing'),false);
});
test('late ended event from old camera cannot stop the new camera',async()=>{
 const e=env();e.run(`let callbacks=[],stops=0;navigator.mediaDevices={getUserMedia:async()=>{const track={stop(){stops++},addEventListener(name,fn){callbacks.push(fn)}};return {getTracks:()=>[track],getVideoTracks:()=>[track]}}}`);
 await e.run('startCamera()');e.run('stopCamera()');await e.run('startCamera()');e.run('callbacks[0]()');
 assert.notEqual(e.run('cameraStream'),null);assert.equal(e.run('stops'),1);e.run('disconnectLive()');
});
test('repeated provider failures update one notice per category',async()=>{
 const e=env();await e.run('connectLive()');const ws=e.sockets[0];
 for(let i=0;i<20;i++)ws.onmessage({data:JSON.stringify({type:'error',scope:'claim_update',code:'provider_quota',session_id:'initial',message:'Usage limit',event_id:'error-'+i})});
 assert.equal(e.run('state.transcript.filter(t=>t.speaker==="System").length'),1);
 ws.onmessage({data:JSON.stringify({type:'error',scope:'claim_update',code:'provider_unavailable',session_id:'initial',message:'Service unavailable'})});
 assert.equal(e.run('state.transcript.filter(t=>t.speaker==="System").length'),1);e.run('disconnectLive()');
});
test('pending provider update shows retained conversation rather than completion',()=>{
 const e=env();e.run('state={...emptyState,transcript:[{id:"u",speaker:"Claimant",text:"October 3"}],classification_pending:true,updates_paused:true};renderNotes()');
 assert(e.elements.get('#notes').innerHTML.includes('latest details still need to be added'));
});
test('provider diagnostics stay out of the customer conversation and team feed',()=>{
 const e=env();e.run(`showServiceNotice({code:'provider_access',message:'Check SDK credentials secret-detail'});state.tool_activity=[{id:'x',name:'sync_claim_packet',phase:'error',headline:'RESOURCE_EXHAUSTED secret-detail'}];render()`);
 assert(!e.elements.get('#transcript').innerHTML.includes('secret-detail'));
 assert(!e.elements.get('#teamFeed').innerHTML.includes('secret-detail'));
 assert(!e.elements.get('#notes').innerHTML.includes('secret-detail'));
 assert(e.elements.get('#notes').innerHTML.includes('has not been submitted'));
});
test('failed photo analysis is pending review rather than a negative image assessment',()=>{
 const e=env();e.run(`state={...emptyState,evidence_photos:[{id:'p',analysis_status:'failed',confirmed:false,caption:'Original photo',data_url:'data:image/jpeg;base64,AA=='}]};renderPinboard()`);
 const html=e.elements.get('#pinboard').innerHTML;assert(html.includes('review pending'));assert(html.includes('has not been assessed yet'));assert(!html.includes('Claim not confirmed by this image'));assert(html.includes('Retry analysis'));
});
test('repeated unsupported microphone attempts produce one quiet actionable notice',async()=>{
 const e=env();await e.run('startLiveVoice()');await e.run('startLiveVoice()');
 assert.equal(e.run('serviceNotices.size'),1);assert(!e.elements.get('#transcript').innerHTML.includes('Voice'));
 assert(e.elements.get('#notes').innerHTML.includes('continue by typing'));
});
test('worklet registration failure does not claim lack of browser support',async()=>{
 const e=env();e.run(`navigator.mediaDevices={getUserMedia:async()=>({getTracks:()=>[{stop(){}}]})};AudioContext.prototype.audioWorklet={addModule:async()=>{throw new Error('Load failed')}};AudioContext.prototype.createMediaStreamSource=()=>({connect(){},disconnect(){}});window.AudioWorkletNode=class{};`);
 await e.run('startLiveVoice()');assert(e.elements.get('#notes').innerHTML.includes('Voice could not start'));assert(!e.elements.get('#notes').innerHTML.includes('not available in this browser'));e.run('disconnectLive()');
});
test('stale microphone ended callback cannot stop a replacement microphone',async()=>{
 const e=env();e.run(`let ended=[];navigator.mediaDevices={getUserMedia:async()=>({getTracks:()=>[{stop(){}}],getAudioTracks:()=>[{addEventListener(n,f){ended.push(f)}}]})};AudioContext.prototype.audioWorklet={addModule:async()=>{}};AudioContext.prototype.createMediaStreamSource=()=>({connect(){},disconnect(){}});window.AudioWorkletNode=globalThis.AudioWorkletNode=class{constructor(){this.port={postMessage(){},close(){}}}connect(){}disconnect(){}};`);
 await e.run('startLiveVoice()');e.run('stopLiveVoice(false)');await e.run('startLiveVoice()');e.run('ended[0]()');assert.equal(e.run('isRecording'),true);e.run('disconnectLive()');
});
test('unprocessed transcript is labeled pending rather than silently showing zero progress',()=>{
 const e=env();e.run('state={...emptyState,progress:0,classification_pending:true};renderNeeded()');assert.equal(e.elements.get('#readiness').textContent,'0% collected · update pending');
});
(async()=>{let failed=0;for(const [name,fn]of tests){try{await fn();console.log('PASS '+name)}catch(error){failed++;console.error('FAIL '+name,error)}}console.log(`${tests.length-failed} client regression tests passed; ${failed} failed`);if(failed)process.exitCode=1})().catch(e=>{console.error(e);process.exitCode=1});
