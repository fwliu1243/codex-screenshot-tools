const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const util = require('node:util');
const source = fs.readFileSync('vscode/extension.cjs','utf8');
const png = Buffer.from([137,80,78,71,13,10,26,10,0]);
let mode, files, actions, errors, captureCommand;
const fakeExec = function() {};
fakeExec[util.promisify.custom] = async (exe) => {
  if(exe === 'powershell.exe') {
    if(mode==='fallback') throw new Error('No accessible composer');
    return {stdout:'{"ok":true}'};
  }
  if(mode==='cancel') return {stdout:'{"cancelled":true}'};
  if(mode==='invalid') return {stdout:'{"dataUrl":"bad"}'};
  return {stdout:JSON.stringify({dataUrl:'data:image/png;base64,'+png.toString('base64'),targetWindow:123})};
};
const vscode = {
 workspace: {getConfiguration:()=>({get:()=>''}),fs:{createDirectory:async()=>{},writeFile:async(uri,bytes)=>files.push({uri,bytes})}},
 Uri:{joinPath:(uri,...parts)=>({fsPath:uri.fsPath+'/'+parts.join('/')})},
 extensions:{getExtension:()=>({activate:async()=>{}})},
 StatusBarAlignment:{Right:1},
 window:{createStatusBarItem:()=>({show(){}}),showErrorMessage:m=>errors.push(m),setStatusBarMessage(){}},
 commands:{registerCommand:(name,handler)=>{captureCommand=handler;return{};},executeCommand:async(...args)=>actions.push(args)},
};
const moduleMock={exports:{}};
vm.runInNewContext(source,{require:name=>name==='vscode'?vscode:name==='node:child_process'?{execFile:fakeExec}:require(name),module:moduleMock,process:{platform:'win32'},Buffer});
moduleMock.exports.activate({extensionPath:'C:/extension',globalStorageUri:{fsPath:'C:/storage'},subscriptions:[]});
(async()=>{
 for(const scenario of ['paste','fallback','cancel','invalid']) {
  mode=scenario;files=[];actions=[];errors=[];
  await captureCommand();
  assert.equal(actions[0][0],'chatgpt.openSidebar');
  if(scenario==='paste'||scenario==='fallback') {
   assert.equal(files.length,1);assert.deepEqual(files[0].bytes,png);assert.equal(errors.length,0);
   assert.equal(actions.some(a=>a[0]==='chatgpt.addFileToThread'),scenario==='fallback');
  } else {assert.equal(files.length,0);assert.equal(errors.length,scenario==='invalid'?1:0);}
  assert.ok(actions.every(a=>['chatgpt.openSidebar','chatgpt.addFileToThread'].includes(a[0])));
 }
 console.log('PASS: VS Code image paste, file fallback, cancellation, invalid output; no send command');
})().catch(e=>{console.error(e);process.exitCode=1;});
