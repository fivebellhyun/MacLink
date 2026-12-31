import type {ConnectionMode} from './remote-client';

/** A connection that lasted this long proved its route; losing it is an outage, not a blocked route. */
export const STABLE_MS=30000;
/** Consecutive attempts without any connection before a session that once worked is given up. */
export const MAX_FAILED_ATTEMPTS=6;

/**
 * Chooses the route after a transport loss. TURN/TLS is a fallback for one attempt, never a
 * permanent downgrade: it carries everything in one TCP stream and is the slowest route.
 */
export class TransportRecovery {
 preferred:ConnectionMode;
 private mode:ConnectionMode;
 private connectedAt:number|null=null;
 private everConnected=false;
 private failures=0;
 constructor(preferred:ConnectionMode){this.preferred=preferred;this.mode=preferred;}
 /** The user explicitly chose a route for the rest of this session. */
 prefer(mode:ConnectionMode){this.preferred=this.mode=mode;}
 /** A new peer is being created for this route. */
 started(mode:ConnectionMode){this.mode=mode;this.connectedAt=null;}
 connected(now:number){this.connectedAt??=now;this.everConnected=true;this.failures=0;}
 /** Route for a reconnection that does not follow a transport failure. */
 resumeMode(now:number):ConnectionMode{return this.connectedAt!==null&&now-this.connectedAt>=STABLE_MS?this.preferred:this.mode;}
 /** Route after a transport failure, or null when every allowed attempt has failed. */
 next(tlsAvailable:boolean,now:number):ConnectionMode|null{
  if(this.connectedAt!==null&&now-this.connectedAt>=STABLE_MS)return this.mode=this.preferred;
  if(this.connectedAt===null)this.failures++;
  const canFallBack=this.preferred==='auto'&&tlsAvailable;
  if(this.failures>=(this.everConnected?MAX_FAILED_ATTEMPTS:canFallBack?2:1))return null;
  // Remember the choice now: preparing the attempt can fail before started().
  return this.mode=canFallBack&&this.mode==='auto'?'tls':this.preferred;
 }
}

/** ICE often recovers by itself; a closed control channel never does. */
export function transportLost(disconnectedAt:number,now:number,recoverable:boolean):boolean{
 return disconnectedAt>0&&now-disconnectedAt>(recoverable?10000:5000);
}
