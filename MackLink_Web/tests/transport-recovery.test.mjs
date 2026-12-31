import {test} from 'node:test';
import assert from 'node:assert/strict';
import {TransportRecovery,transportLost,MAX_FAILED_ATTEMPTS} from '../lib/transport-recovery.ts';

test('a first connection tries TURN/TLS once and then reports failure',()=>{
 const auto=new TransportRecovery('auto');
 assert.equal(auto.next(true,0),'tls');auto.started('tls');assert.equal(auto.next(true,1),null);
 assert.equal(new TransportRecovery('auto').next(false,0),null);
 assert.equal(new TransportRecovery('tls').next(true,0),null);
});
test('losing an established TURN/TLS connection reconnects instead of ending the session',()=>{
 for(const lived of [1000,60000]){const tls=new TransportRecovery('tls');tls.connected(0);assert.equal(tls.next(true,lived),'tls');}
});
test('TURN/TLS is never a permanent downgrade of automatic mode',()=>{
 const auto=new TransportRecovery('auto');auto.connected(0);
 assert.equal(auto.next(true,60000),'auto','a proven route is retried first');
 auto.started('auto');assert.equal(auto.next(true,70000),'tls');
 auto.started('tls');auto.connected(80000);
 assert.equal(auto.resumeMode(81000),'tls');assert.equal(auto.resumeMode(200000),'auto');
 assert.equal(auto.next(true,200000),'auto');
});
test('a route that drops soon after connecting is alternated and never counts as a failed attempt',()=>{
 const auto=new TransportRecovery('auto');let mode='auto';
 for(let i=0;i<20;i++){auto.started(mode);auto.connected(i*10000);const next=auto.next(true,i*10000+5000);assert.equal(next,mode==='auto'?'tls':'auto');mode=next;}
});
test('a session that worked before gives up only after bounded consecutive failures',()=>{
 const tls=new TransportRecovery('tls');tls.connected(0);tls.started('tls');
 for(let i=1;i<MAX_FAILED_ATTEMPTS;i++){assert.equal(tls.next(true,i),'tls');tls.started('tls');}
 assert.equal(tls.next(true,99),null);
});
test('a recoverable ICE interruption gets longer than a closed control channel',()=>{
 assert.equal(transportLost(0,99999,false),false);
 assert.equal(transportLost(1000,6001,false),true);assert.equal(transportLost(1000,6001,true),false);
 assert.equal(transportLost(1000,11001,true),true);
});
test('a fallback chosen before its attempt could be prepared is not forgotten',()=>{
 const auto=new TransportRecovery('auto');assert.equal(auto.next(true,0),'tls');assert.equal(auto.resumeMode(1),'tls');
 const chosen=new TransportRecovery('auto');chosen.connected(0);chosen.prefer('tls');assert.equal(chosen.resumeMode(1),'tls');
});
