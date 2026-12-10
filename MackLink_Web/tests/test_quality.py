import re, sys, unittest, asyncio, concurrent.futures
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'connector'))
from PIL import Image
from quality import PROFILES, QualitySettings, prepare_capture
from media import DesktopVideoTrack, ScreenImage, screen_frame
import media as media_module

class QualityTests(unittest.TestCase):
 def test_profile_contract_and_untrusted_values(self):
  source=(Path(__file__).resolve().parents[1]/'lib/quality.ts').read_text()
  rows=re.findall(r"id:'(\w+)'.*?width:(\d+|null),height:(\d+|null),fps:(\d+),targetMbps:(\d+),maxMbps:(\d+)",source)
  self.assertEqual({name:(None if w=='null' else int(w),h,int(fps),int(target)*1000000,int(maximum)*1000000) for name,w,h,fps,target,maximum in rows},{name:(p.size,'null',p.fps,p.target_bitrate,p.max_bitrate) for name,p in PROFILES.items()})
  q=QualitySettings()
  for bad in (None,{},'__proto__','4k','shell'):
   self.assertFalse(q.select(bad));self.assertEqual(q.name,'balanced')
 def test_capture_is_bounded_without_upscaling(self):
  for profile in PROFILES.values():
   out=prepare_capture(Image.new('RGB',(4000,2500)),profile)
   self.assertEqual(out.size,(profile.size,round(2500*profile.size/4000)) if profile.size else (4000,2500))
   small=prepare_capture(Image.new('RGB',(800,500)),profile)
   self.assertEqual(small.size,(800,500))
  self.assertEqual(prepare_capture(Image.new('RGB',(2560,1664)),PROFILES['balanced']).size,(1600,1040))
  self.assertEqual(prepare_capture(Image.new('RGB',(900,1601)),PROFILES['low']).size,(900,1601))
  self.assertEqual(prepare_capture(Image.new('RGB',(5120,3200)),PROFILES['ultra']).size,(2560,1600))
  self.assertEqual(prepare_capture(Image.new('RGB',(1000,625)),PROFILES['ultra']).size,(1000,625))
 def test_live_track_changes_resolution_fps_and_preserves_timestamps(self):
  async def run():
   q=QualitySettings();pool=concurrent.futures.ThreadPoolExecutor(max_workers=1)
   track=DesktopVideoTrack(lambda:prepare_capture(Image.new('RGB',(3840,2400),(40,110,70)),q.profile),pool,q.profile.fps)
   try:
    previous=-1
    for name in ('balanced','low','high','ultra'):
     q.select(name,track);frame=await track.recv()
     width=PROFILES[name].size or 3840
     self.assertEqual((frame.width,frame.height),(width,round(2400*width/3840)));self.assertEqual(track.fps,PROFILES[name].fps);self.assertGreater(frame.pts,previous);previous=frame.pts
   finally:track.stop();pool.shutdown()
  asyncio.run(run())
 def test_track_validates_initial_and_updated_frame_rates(self):
  for fps in (1,30,60):
   track=DesktopVideoTrack(None,None,fps)
   self.assertEqual(track.fps,fps);track.set_fps(60);self.assertEqual(track.fps,60);track.stop()
  for bad in (0,61,True,None,'60',float('nan'),float('inf')):
   with self.assertRaises(ValueError):DesktopVideoTrack(None,None,bad)
   track=DesktopVideoTrack(None,None)
   try:
    with self.assertRaises(ValueError):track.set_fps(bad)
   finally:track.stop()
 def test_capture_start_pacing_includes_work_without_a_catchup_backlog(self):
  async def run():
   now=[0.0];starts=[];delays=[];real_loop=asyncio.get_running_loop()
   async def sleep(delay):delays.append(delay);now[0]+=delay
   def capture():starts.append(now[0]);now[0]+=.006;return Image.new('RGB',(32,20))
   def execute(executor,callback):
    future=real_loop.create_future();future.set_result(callback());return future
   original_frame=media_module.VideoFrame
   def convert(image):
    now[0]+=.002
    return original_frame.from_image(image)
   fake_asyncio=SimpleNamespace(sleep=sleep,get_running_loop=lambda:SimpleNamespace(run_in_executor=execute),CancelledError=asyncio.CancelledError,Event=asyncio.Event)
   with patch.object(media_module,'time',SimpleNamespace(monotonic=lambda:now[0])),patch.object(media_module,'asyncio',fake_asyncio),patch.object(media_module,'VideoFrame',SimpleNamespace(from_image=convert)):
    track=DesktopVideoTrack(capture,None,60)
    try:
     frames=[await track.recv(),await track.recv()]
     now[0]+=.1  # A delayed encoder/consumer must not cause queued catch-up frames.
     frames.extend((await track.recv(),await track.recv()))
     self.assertAlmostEqual(starts[0],0)
     self.assertAlmostEqual(starts[1]-starts[0],1/60)
     self.assertAlmostEqual(starts[2]-starts[1],.108)
     self.assertAlmostEqual(starts[3]-starts[2],1/60)
     self.assertAlmostEqual(delays[1],1/60-.008)
     self.assertEqual(delays[2],0)
     self.assertTrue(all(b.pts>a.pts for a,b in zip(frames,frames[1:])))
    finally:track.stop()
  asyncio.run(run())
 def test_raw_screen_is_converted_once_with_scaling_and_padded_rows(self):
  orange=b'\x10\x80\xf0\xff'
  frame=screen_frame(ScreenImage(orange*3000*20,3000,20,3000*4),PROFILES['balanced'].size)
  self.assertEqual((frame.width,frame.height,frame.format.name),(1600,11,'yuv420p'))
  r,g,b=frame.to_image().getpixel((800,5));self.assertTrue(r>220 and 100<g<150 and b<40)
  # Source rows may carry padding after the visible pixels; it must not shift the image.
  padded=(b'\x00\x00\xff\xff'*6+b'\x00'*12)*4
  small=screen_frame(ScreenImage(padded,6,4,6*4+12))
  self.assertEqual((small.width,small.height),(6,4))
  image=small.to_image()
  for x,y in ((0,0),(5,0),(0,3),(5,3)):
   r,g,b=image.getpixel((x,y));self.assertTrue(r>220 and g<40 and b<40)
 def test_unchanged_screen_is_skipped_until_it_changes_keepalive_or_pause(self):
  async def run():
   now=[0.0];captures=[];real_loop=asyncio.get_running_loop()
   screens=[b'\x00',b'\x00',b'\x00',b'\xff']
   def capture():
    captures.append(now[0])
    return ScreenImage((screens.pop(0) if screens else b'\xff')*64,4,4,16)
   async def sleep(delay):now[0]+=delay
   def execute(executor,callback):
    future=real_loop.create_future();future.set_result(callback());return future
   fake_asyncio=SimpleNamespace(sleep=sleep,get_running_loop=lambda:SimpleNamespace(run_in_executor=execute),CancelledError=asyncio.CancelledError,Event=asyncio.Event)
   with patch.object(media_module,'time',SimpleNamespace(monotonic=lambda:now[0])),patch.object(media_module,'asyncio',fake_asyncio):
    track=DesktopVideoTrack(capture,None,10,keepalive=1)
    try:
     first=await track.recv();self.assertEqual((first.pts,len(captures)),(0,1))
     changed=await track.recv();self.assertEqual(len(captures),4)
     self.assertAlmostEqual(changed.pts/90000,.3,places=3)
     # A static screen is resent once per keepalive, not once per frame.
     kept=await track.recv();self.assertGreaterEqual(kept.pts/90000,1.29);self.assertLessEqual(kept.pts/90000,1.41)
     self.assertLessEqual(len(captures),15)
     track.pause();track.resume();count=len(captures)
     resumed=await track.recv();self.assertEqual(len(captures),count+1);self.assertGreater(resumed.pts,kept.pts)
    finally:track.stop()
  asyncio.run(run())
 def test_only_current_encoder_receives_quality_changes(self):
  class Encoding:
   def __init__(self):self.names=[]
   def set_profile(self,name,profile):self.names.append(name)
  q=QualitySettings();first=Encoding();second=Encoding()
  q.bind_encoding(first);q.select('ultra');q.bind_encoding(second);q.select('high');q.bind_encoding(None);q.select('low')
  self.assertEqual(first.names,['balanced','ultra']);self.assertEqual(second.names,['ultra','high'])

if __name__=='__main__':unittest.main()
