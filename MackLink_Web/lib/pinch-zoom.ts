/** Local zoom of the remote screen: translate (px) then scale, with transform-origin at the top left. */
export type ZoomView={scale:number;x:number;y:number};
export type Point={x:number;y:number};
export const ZOOM_IDENTITY:ZoomView=Object.freeze({scale:1,x:0,y:0});
export const MAX_ZOOM=5;
/** Ending a pinch below this scale snaps back to the whole screen. */
export const ZOOM_SNAP=1.05;

const distance=(a:Point,b:Point)=>Math.hypot(a.x-b.x,a.y-b.y);
const midpoint=(a:Point,b:Point):Point=>({x:(a.x+b.x)/2,y:(a.y+b.y)/2});

/** Keeps the scale in range and the zoomed content covering the whole box. */
export function clampZoom(view:ZoomView,width:number,height:number):ZoomView{
 const scale=Math.min(MAX_ZOOM,Math.max(1,Number.isFinite(view.scale)?view.scale:1));
 const x=Number.isFinite(view.x)?view.x:0,y=Number.isFinite(view.y)?view.y:0;
 return {scale,x:Math.min(0,Math.max(width-width*scale,x)),y:Math.min(0,Math.max(height-height*scale,y))};
}

/**
 * The view after two fingers moved from `a0`/`b0` to `a1`/`b1` (box coordinates): the spread sets
 * the scale and the content under the starting midpoint follows the current midpoint.
 */
export function pinchZoom(start:ZoomView,a0:Point,b0:Point,a1:Point,b1:Point,width:number,height:number):ZoomView{
 const before=distance(a0,b0),after=distance(a1,b1);
 const scale=Math.min(MAX_ZOOM,Math.max(1,start.scale*(before>0?after/before:1)));
 const m0=midpoint(a0,b0),m1=midpoint(a1,b1);
 const cx=(m0.x-start.x)/start.scale,cy=(m0.y-start.y)/start.scale;
 return clampZoom({scale,x:m1.x-cx*scale,y:m1.y-cy*scale},width,height);
}

/** Snaps an almost unzoomed view back to the identity once the fingers lift. */
export function settleZoom(view:ZoomView,width:number,height:number):ZoomView{
 return view.scale<ZOOM_SNAP?{...ZOOM_IDENTITY}:clampZoom(view,width,height);
}

export function zoomTransform(view:ZoomView){
 return view.scale===1&&view.x===0&&view.y===0?'':`translate3d(${view.x}px,${view.y}px,0) scale(${view.scale})`;
}
