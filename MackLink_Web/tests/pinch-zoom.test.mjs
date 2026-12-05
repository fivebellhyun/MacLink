import {test} from 'node:test';
import assert from 'node:assert/strict';
import {clampZoom,pinchZoom,settleZoom,zoomTransform,MAX_ZOOM,ZOOM_IDENTITY} from '../lib/pinch-zoom.ts';

test('spreading two fingers zooms around their midpoint',()=>{
 const view=pinchZoom(ZOOM_IDENTITY,{x:150,y:100},{x:250,y:100},{x:100,y:100},{x:300,y:100},400,200);
 assert.equal(view.scale,2);
 // The content point under the midpoint (200,100) stays under it.
 assert.equal(view.x+200*view.scale,200);
 assert.equal(view.y+100*view.scale,100);
});

test('zoom never goes below the whole screen or above the maximum',()=>{
 assert.equal(pinchZoom(ZOOM_IDENTITY,{x:0,y:0},{x:100,y:0},{x:40,y:0},{x:60,y:0},400,200).scale,1);
 assert.equal(pinchZoom(ZOOM_IDENTITY,{x:0,y:0},{x:10,y:0},{x:0,y:0},{x:400,y:0},400,200).scale,MAX_ZOOM);
});

test('panning keeps the zoomed screen covering the box',()=>{
 assert.deepEqual(clampZoom({scale:2,x:50,y:-1000},400,200),{scale:2,x:0,y:-200});
 const moved=pinchZoom({scale:2,x:-100,y:-50},{x:100,y:100},{x:200,y:100},{x:150,y:100},{x:250,y:100},400,200);
 assert.equal(moved.scale,2);assert.equal(moved.x,-50);
});

test('a nearly unzoomed view snaps back and identity has no transform',()=>{
 assert.deepEqual(settleZoom({scale:1.03,x:-5,y:-2},400,200),{...ZOOM_IDENTITY});
 assert.equal(zoomTransform(ZOOM_IDENTITY),'');
 assert.equal(zoomTransform({scale:2,x:-10,y:-5}),'translate3d(-10px,-5px,0) scale(2)');
});
