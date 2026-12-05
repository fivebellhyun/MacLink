/**
 * What the Mac must do so its text matches the phone's hidden input: delete `backspaces`
 * characters, then type `text`. Live composition (for example Korean jamo) is mirrored too,
 * so typing never waits for the phone keyboard to finish composing.
 */
export function imeDiff(previous:string,next:string):{backspaces:number;text:string}{
 const before=Array.from(previous),after=Array.from(next);
 let common=0;while(common<before.length&&common<after.length&&before[common]===after[common])common++;
 return {backspaces:before.length-common,text:after.slice(common).join('')};
}
