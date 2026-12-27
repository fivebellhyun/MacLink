import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from 'typescript';
import {InputSourceSwitch} from '../lib/input-source-switch.ts';
import {DEFAULT_KEYBOARD_MAPPING,KeyboardMapper,isCapsLockPress} from '../lib/keyboard-mapping.ts';

const label=event=>event.type==='key'?event.code+(event.down?' down':' up'):event.type;
function recorder(t){
 t.mock.timers.enable({apis:['setTimeout','Date']});
 const log=[];
 // One tick() call runs every due timer at its final time, so step through the milliseconds instead.
 const advance=ms=>{for(let i=0;i<ms;i++)t.mock.timers.tick(1);};
 return {log,advance,record:event=>log.push([Date.now(),label(event)]),names:()=>log.splice(0).map(([,name])=>name)};
}

test('a press sends Control-Space and never releases both keys at the same moment',t=>{
 const {log,record,advance}=recorder(t),input=new InputSourceSwitch(record);
 input.press(Date.now());
 advance(1000);
 assert.deepEqual(log,[[0,'ControlLeft down'],[0,'Space down'],[30,'ControlLeft up'],[90,'Space up']]);
});

test('input right after a press waits for Control but keeps the pause before Space',t=>{
 const {log,record,advance}=recorder(t),input=new InputSourceSwitch(record);
 input.press(Date.now());
 advance(15);
 input.releaseControl();input.releaseControl();
 advance(1000);
 assert.deepEqual(log,[[0,'ControlLeft down'],[0,'Space down'],[15,'ControlLeft up'],[75,'Space up']]);
 input.releaseControl();
 assert.equal(log.length,4);
});

test('every press switches again, even before the previous one has finished',t=>{
 const {names,record,advance}=recorder(t),input=new InputSourceSwitch(record);
 const shortcut=['ControlLeft down','Space down','ControlLeft up','Space up'];
 input.press(Date.now());advance(85);
 input.press(Date.now());advance(1000);
 // A busy page can still owe both key-ups when the next press arrives.
 input.press(Date.now());input.press(Date.now()+150);advance(1000);
 assert.deepEqual(names(),[...shortcut,...shortcut,...shortcut,...shortcut]);
});

test('one press reported twice within a few milliseconds switches once',t=>{
 const {names,record,advance}=recorder(t),input=new InputSourceSwitch(record);
 const shortcut=['ControlLeft down','Space down','ControlLeft up','Space up'];
 // Other input between both reports must not turn the second one into a new press.
 input.press(Date.now());advance(8);input.releaseControl();advance(7);input.press(Date.now());advance(1000);
 assert.deepEqual(names(),shortcut);
 input.press(Date.now());advance(100);input.press(Date.now());advance(1000);
 assert.deepEqual(names(),[...shortcut,...shortcut]);
});

test('a cancelled press sends nothing more',t=>{
 const {names,record,advance}=recorder(t),input=new InputSourceSwitch(record);
 input.press(Date.now());input.cancel();input.releaseControl();
 advance(1000);
 assert.deepEqual(names(),['ControlLeft down','Space down']);
 input.press(Date.now());advance(1000);
 assert.deepEqual(names(),['ControlLeft down','Space down','ControlLeft up','Space up']);
});

// Runs the viewer's own key handling against the real mapper and shortcut.
function viewer(record,platform,touchDevice=false){
 const text=readFileSync(new URL('../components/remote-viewer.tsx',import.meta.url),'utf8');
 const root=ts.createSourceFile('remote-viewer.tsx',text,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX),found=[];
 (function visit(node){if(ts.isFunctionDeclaration(node)&&['send','sendKey','key','imeKey'].includes(node.name?.text))found.push(node.getText(root));ts.forEachChild(node,visit);})(root);
 assert.equal(found.length,4);
 const ref=current=>({current}),inputSource=ref(null);
 const values={keyboard:ref(new KeyboardMapper()),mapping:ref(DEFAULT_KEYBOARD_MAPPING),inputSource,isCapsLockPress,navigator:{platform},touchDevice,keyboardWanted:ref(false),composing:ref(false),focused:ref(true),canControl:()=>true,settingsOpen:false,pointerMoves:ref(null),active:ref(true),live:ref(true),inputBlocked:ref(false),s:{mode:'control'},transmitInput:record};
 const compiled=ts.transpileModule(found.join('\n'),{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
 const ui=new Function(...Object.keys(values),compiled+';return{send,key,imeKey};')(...Object.values(values));
 inputSource.current=new InputSourceSwitch(event=>ui.send(event));
 const flags={ctrlKey:false,metaKey:false,altKey:false,shiftKey:false};
 const event=(code,extra)=>({...flags,code,key:code,repeat:false,timeStamp:Date.now(),nativeEvent:{},preventDefault(){},stopPropagation(){},...extra});
 // On touch devices keys reach the viewer through its hidden text field.
 const press=touchDevice?ui.imeKey:ui.key;
 return {...ui,values,down:(code,extra)=>press(event(code,extra),true),up:(code,extra)=>press(event(code,extra),false)};
}

// However long the key is held, and with or without repeats.
for(const [device,platform,touchDevice] of [['Windows','Win32',false],['an iPad with a keyboard','MacIntel',true]])test(`each Caps Lock press on ${device} switches the Mac once and is never forwarded`,t=>{
 const {names,record,advance}=recorder(t),ui=viewer(record,platform,touchDevice);
 for(const held of [20,300,20]){
  ui.down('CapsLock');advance(held);ui.down('CapsLock',{repeat:true});advance(held);ui.up('CapsLock');advance(500);
  assert.deepEqual(names(),['ControlLeft down','Space down','ControlLeft up','Space up']);
 }
});

test('a viewer on a Mac switches once per press, whichever events the browser sends',t=>{
 const {names,record,advance}=recorder(t),ui=viewer(record,'MacIntel');
 const once=(...events)=>{for(const send of events){send();advance(6);}advance(500);assert.deepEqual(names(),['ControlLeft down','Space down','ControlLeft up','Space up']);};
 const down=()=>ui.down('CapsLock'),up=()=>ui.up('CapsLock');
 once(down);once(up);once(down);
 // With "Use the Caps Lock key to switch to and from ABC" macOS can report one press twice.
 once(down,down);once(down,up);once(up);
});

test('capitals on the phone\'s own keyboard do not switch the Mac',t=>{
 const {names,record,advance}=recorder(t),ui=viewer(record,'iPhone',true);
 ui.values.keyboardWanted.current=true;
 ui.down('CapsLock');advance(400);ui.up('CapsLock');advance(400);
 assert.deepEqual(names(),[]);
});

test('keys around a Caps Lock press are never combined with the shortcut',t=>{
 const {names,record,advance}=recorder(t),ui=viewer(record,'Win32'),shift={shiftKey:true};
 // Shift+T and Space are still held when Caps Lock goes down; Shift is held into the next letter.
 ui.down('ShiftLeft',shift);ui.down('KeyT',shift);ui.down('Space',shift);
 ui.down('CapsLock',shift);
 assert.deepEqual(names(),['ShiftLeft down','KeyT down','Space down','ShiftLeft up','KeyT up','Space up','ControlLeft down','Space down']);
 // The first later event restores Shift, after Control is up. Released keys are not released again.
 ui.up('CapsLock',shift);
 assert.deepEqual(names(),[]);
 ui.up('KeyT',shift);ui.up('Space',shift);
 assert.deepEqual(names(),['ControlLeft up','ShiftLeft down']);
 ui.down('KeyK',shift);ui.up('KeyK',shift);ui.up('ShiftLeft');
 assert.deepEqual(names(),['KeyK down','KeyK up','ShiftLeft up']);
 advance(500);
 assert.deepEqual(names(),['Space up']);
});

test('losing focus during the shortcut leaves nothing to send afterwards',t=>{
 const {names,record,advance}=recorder(t),ui=viewer(record,'Win32');
 ui.down('CapsLock');names();
 ui.send({type:'release'});
 advance(500);
 assert.deepEqual(names(),['release']);
});
