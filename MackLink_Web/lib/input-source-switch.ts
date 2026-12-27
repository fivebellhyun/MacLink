import type {RemoteKey} from './keyboard-mapping.ts';

// How long Control and Space are held together.
const HOLD_MS=30;
// How far apart the two keys are released. The Mac needs a few milliseconds; the rest is for the network.
const RELEASE_GAP_MS=60;
// A viewer on macOS can report one Caps Lock press twice, a few milliseconds apart.
const SAME_PRESS_MS=80;

/**
 * Switches the Mac between its last two input sources (한/영) with ⌃Space, the macOS shortcut for
 * "Select the previous input source". macOS does not react to a Caps Lock posted by the Connector.
 *
 * macOS 26 and 27 undo the switch when Control and Space are released at the same moment, so
 * Control goes up first and Space follows after a pause.
 */
export class InputSourceSwitch {
 private pressedAt=-Infinity;
 private controlDown=false;
 private timer:ReturnType<typeof setTimeout>|null=null;
 private deliver:(event:RemoteKey)=>void;
 constructor(deliver:(event:RemoteKey)=>void){this.deliver=deliver;}
 /** `at` is the time of the key event in milliseconds. */
 press(at:number){
  if(at-this.pressedAt<SAME_PRESS_MS)return;
  this.pressedAt=at;this.finish();
  this.key('ControlLeft',true);this.key('Space',true);
  this.controlDown=true;this.wait(()=>this.releaseControl(),HOLD_MS);
 }
 /** Call before sending any other input, so that it does not turn into a Control shortcut. */
 releaseControl(){
  if(!this.controlDown)return;
  this.controlDown=false;this.key('ControlLeft',false);this.wait(()=>this.finish(),RELEASE_GAP_MS);
 }
 /** Forget the shortcut without sending anything: the Mac has already released every key. */
 cancel(){if(this.timer!==null)clearTimeout(this.timer);this.timer=null;this.controlDown=false;}
 private finish(){
  this.releaseControl();if(this.timer===null)return;
  this.cancel();this.key('Space',false);
 }
 private wait(next:()=>void,ms:number){if(this.timer!==null)clearTimeout(this.timer);this.timer=setTimeout(next,ms);}
 private key(code:string,down:boolean){this.deliver({type:'key',code,down});}
}
