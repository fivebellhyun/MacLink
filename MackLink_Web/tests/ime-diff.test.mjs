import {test} from 'node:test';
import assert from 'node:assert/strict';
import {imeDiff} from '../lib/ime-diff.ts';

test('typing appends and deleting sends backspaces',()=>{
 assert.deepEqual(imeDiff('','a'),{backspaces:0,text:'a'});
 assert.deepEqual(imeDiff('ab','a'),{backspaces:1,text:''});
 assert.deepEqual(imeDiff('abc','abc'),{backspaces:0,text:''});
});

test('Korean composition replaces the syllable being composed',()=>{
 assert.deepEqual(imeDiff('ㅎ','하'),{backspaces:1,text:'하'});
 assert.deepEqual(imeDiff('하','한'),{backspaces:1,text:'한'});
 assert.deepEqual(imeDiff('한','한ㄱ'),{backspaces:0,text:'ㄱ'});
 assert.deepEqual(imeDiff('한ㄱ','한그'),{backspaces:1,text:'그'});
});

test('autocorrect and emoji count whole characters',()=>{
 assert.deepEqual(imeDiff('teh','the '),{backspaces:2,text:'he '});
 assert.deepEqual(imeDiff('a😀','a'),{backspaces:1,text:''});
});
