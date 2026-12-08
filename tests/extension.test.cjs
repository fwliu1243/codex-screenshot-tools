const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const util = require('node:util');
const source = fs.readFileSync('vscode/extension.cjs', 'utf8');

function fixture(mode='success') {
  let command, resolve, calls=[], errors=[], actions=[], killed=0;
  const child={killed:false,kill(){this.killed=true;killed++;}};
  const fakeExec=function(){};
  fakeExec[util.promisify.custom]=(exe,args,options)=>{
    calls.push({exe,args,options});
    let p;
    const probe=args.includes('--probe');
    if(probe && !['invalid','timeout'].includes(mode)) {
      const result=mode==='missing' && calls.length===1?{ok:false,code:'composer_missing'}:mode==='ambiguous'?{ok:false,code:'composer_ambiguous',error:'Multiple visible composers'}:{ok:true,target:4321,composer:'new-draft-without-session'};
      if(mode==='focus-change') vscode.window.state.focused=false;
      p=Promise.resolve({stdout:JSON.stringify(result)});
    }
    else if(mode==='pending') p=new Promise(r=>{resolve=r;});
    else if(mode==='timeout') p=Promise.reject(new Error('timeout'));
    else {
      const result={missing:{ok:true,pasted:true},success:{ok:true,pasted:true},cancel:{cancelled:true},busy:{busy:true},failure:{ok:false,error:'Target changed'},invalid:null}[mode];
      p=Promise.resolve({stdout:mode==='invalid'?'malformed JSON':JSON.stringify(result)});
    }
    p.child=child;return p;
  };
  const vscode={
    workspace:{getConfiguration:()=>({get:()=>''}),fs:{createDirectory:async()=>{}}},
    Uri:{joinPath:(u,...p)=>({fsPath:u.fsPath+'/'+p.join('/')})},
    extensions:{getExtension:()=>({activate:async()=>{}})},StatusBarAlignment:{Right:1},
    window:{state:{focused:true},createStatusBarItem:()=>({show(){}}),showErrorMessage:m=>errors.push(m),setStatusBarMessage(){throw Error('Unwanted success notification');}},
    commands:{registerCommand:(name,fn)=>{command=fn;return{};},executeCommand:async(...a)=>actions.push(a)},
  };
  const mod={exports:{}};
  vm.runInNewContext(source,{require:n=>n==='vscode'?vscode:n==='node:child_process'?{execFile:fakeExec}:require(n),module:mod,process:{platform:'win32',pid:789},Buffer});
  mod.exports.activate({extensionPath:'C:/extension',globalStorageUri:{fsPath:'C:/storage'},subscriptions:[]});
  return {run:()=>command(),dispose:()=>mod.exports.deactivate(),calls,actions,errors,vscode,get killed(){return killed;},resolve:()=>resolve({stdout:'{"ok":true,"pasted":true}'})};
}
(async()=>{
  for(const mode of ['success','cancel','busy','failure','invalid','timeout']) {
    const f=fixture(mode);await f.run();
    assert.equal(f.calls.length,['invalid','timeout'].includes(mode)?1:2);
    if(f.calls.length===2) {const pin=f.calls[1].args.indexOf('--target');assert.equal(f.calls[1].args[pin+1],'4321');}
    const args=f.calls[0].args;
    assert.ok(args[0].endsWith('bridge.py'));
    assert.deepEqual(Array.from(args.slice(1,5)),['--surface','vscode','--owner-pid','789']);
    assert.equal(f.errors.length,['failure','invalid','timeout'].includes(mode)?1:0);
    assert.equal(f.actions.length,0,'A visible new draft must never be replaced by opening the sidebar');
  }
  const background=fixture();background.vscode.window.state.focused=false;await background.run();assert.equal(background.calls.length,0);
  const concurrent=fixture('pending');const first=concurrent.run();await new Promise(setImmediate);await concurrent.run();assert.equal(concurrent.calls.length,2);concurrent.resolve();await first;
  const disposed=fixture('pending');const pending=disposed.run();await new Promise(setImmediate);disposed.dispose();assert.equal(disposed.killed,1);disposed.resolve();await pending;await disposed.run();assert.equal(disposed.calls.length,2);assert.equal(disposed.errors.length,0);
  const missing=fixture('missing');await missing.run();assert.equal(missing.calls.length,3);assert.equal(missing.actions.length,1);assert.equal(missing.actions[0][0],'chatgpt.openSidebar');assert.equal(missing.errors.length,0);
  const ambiguous=fixture('ambiguous');await ambiguous.run();assert.equal(ambiguous.calls.length,1);assert.equal(ambiguous.actions.length,0);assert.equal(ambiguous.errors.length,1);
  const focus=fixture('focus-change');await focus.run();assert.equal(focus.calls.length,1);assert.equal(focus.errors.length,0);
  const fresh=fixture();await fresh.run();await fresh.run();assert.equal(fresh.calls.length,4);assert.equal(fresh.actions.length,0);assert.equal(fresh.errors.length,0);
  console.log('PASS: 13 VS Code scenarios including new drafts, hidden sidebar, ambiguous composers, focus changes, repeated captures: window ownership, serialization, cancellation, busy, malformed output, timeout, disposal, silent success, no file fallback/send');
})().catch(e=>{console.error(e);process.exitCode=1;});
