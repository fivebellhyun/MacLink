import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'connector'))
from aioice import stun
from aiortc import (RTCConfiguration, RTCPeerConnection, RTCSessionDescription, VideoStreamTrack)

from quality import QualitySettings
from transport_pacing import (CONSENT_TIMEOUT, PacedVideoTransport, PathMonitor, _consent_loop,
                              install_consent_tolerance)
from video_encoding import SessionVideoEncoding, install_video_encoding

RTP, RTCP = b'\x80\x60' + bytes(1248), b'\x80\xc8' + bytes(26)


class Time:
    def __init__(self): self.now = 10.0
    def __call__(self): return self.now
    async def sleep(self, delay):
        self.now += max(delay, 0)
        await asyncio.sleep(0)


class Wire:
    state = 'connected'
    def __init__(self, time): self.time, self.packets = time, []
    async def _send_rtp(self, data): self.packets.append((self.time.now, data))


def monitor(time, samples=None):
    return PathMonitor(None, (lambda *item: samples.append(item)) if samples is not None else None, time, time.sleep)


class PacingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.time = Time(); self.wire = Wire(self.time); self.path = monitor(self.time); self.media = True
        self.windows = []
        self.paced = PacedVideoTransport(self.wire, lambda: 1_000_000, lambda: self.media, self.path,
                                         self.windows.append, clock=self.time, sleep=self.time.sleep)

    async def test_a_keyframe_is_spread_at_the_pacing_rate(self):
        for _ in range(100): await self.paced._send_rtp(RTP)
        self.assertAlmostEqual(self.time.now - 10, 1.0, delta=.02)
        self.assertEqual(self.paced.state, 'connected')

    async def test_the_receiving_task_never_waits_and_retransmissions_are_bounded(self):
        self.media = False
        for _ in range(100): await self.paced._send_rtp(RTP)
        self.assertEqual(self.time.now, 10.0)
        self.assertLess(len(self.wire.packets), 30)
        await self.paced._send_rtp(RTCP)
        self.assertEqual(self.wire.packets[-1][1], RTCP)

    async def test_video_stops_while_the_path_is_queued_and_resumes_when_it_drains(self):
        number = self.path.sent(); self.time.now += .02; self.path.answered(number)
        late = self.path.sent(); self.time.now += .2
        self.assertGreater(self.path.queue(), .15)
        task = asyncio.create_task(self.paced._send_rtp(RTP))
        self.time.now += .5  # No probe answered: the path is stalled.
        for _ in range(20): await asyncio.sleep(0)
        self.assertFalse(task.done())
        self.path.answered(late); self.path._last = .02
        await task
        self.assertLess(self.time.now, 12)

    async def test_a_longer_route_slows_video_only_until_it_is_learned(self):
        for _ in range(20):
            number = self.path.sent(); self.time.now += .02; self.path.answered(number); self.time.now += .08
        start, count = self.time.now, len(self.wire.packets)
        while self.time.now - start < 12:
            number = self.path.sent(); self.time.now += .5; self.path.answered(number)
            before = self.time.now
            await self.paced._send_rtp(RTP)
            self.assertLess(self.time.now - before, .1)
        self.assertGreater(len(self.wire.packets) - count, 15)
        self.assertLess(self.path.queue(), .01)

    async def test_heavy_retransmission_is_reported_even_when_dropped(self):
        lost = []
        self.paced._on_loss = lambda: lost.append(1)
        number = self.path.sent(); self.time.now += .02; self.path.answered(number)
        for _ in range(110):
            self.media = True; await self.paced._send_rtp(RTP)
            self.media = False; await self.paced._send_rtp(RTP)
        self.assertTrue(lost)
        self.assertEqual(self.windows, [])

    async def test_a_lost_probe_is_not_mistaken_for_a_queue(self):
        first = self.path.sent(); self.time.now += .02; self.path.answered(first)
        self.path.sent(); self.time.now += .1
        third = self.path.sent(); self.time.now += .02; self.path.answered(third)
        self.time.now += .5
        self.assertLess(self.path.queue(), .01)

    async def test_only_a_clear_window_proves_throughput(self):
        number = self.path.sent(); self.time.now += .02; self.path.answered(number)
        for _ in range(110): await self.paced._send_rtp(RTP)
        self.assertEqual(len(self.windows), 1)
        self.assertAlmostEqual(self.windows[0], 1_000_000, delta=30_000)
        self.path._last = .09  # 70 ms of queue: not held, but no proof of capacity either.
        for _ in range(110): await self.paced._send_rtp(RTP)
        self.assertEqual(len(self.windows), 1)


class RateTests(unittest.TestCase):
    def setUp(self):
        self.time = Time(); self.quality = QualitySettings()
        self.encoding = SessionVideoEncoding(self.quality, self.time)

    def test_standing_queue_lowers_the_rate_once_per_round_trip_and_recovers(self):
        self.encoding.observe_path(.4, .42); first = self.encoding.target_bitrate
        self.assertLess(first, 4_000_000)
        self.encoding.observe_path(.4, .42)
        self.assertEqual(self.encoding.target_bitrate, first)
        for _ in range(20): self.time.now += 1; self.encoding.observe_path(.0, .02)
        self.assertEqual(self.encoding.target_bitrate, 4_000_000)

    def test_proven_throughput_outweighs_a_collapsed_receiver_estimate(self):
        self.encoding.target_bitrate = 300_000
        self.assertEqual(self.encoding.target_bitrate, 300_000)
        self.encoding.observe_throughput(3_000_000)
        self.assertEqual(self.encoding.target_bitrate, 2_700_000)
        self.encoding.observe_loss()
        self.assertEqual(self.encoding.target_bitrate, 300_000)
        self.encoding.observe_throughput(3_000_000)
        self.time.now += 5; self.encoding.observe_path(.5, .52)
        self.assertLess(self.encoding.target_bitrate, 2_700_000)

    def test_small_rate_changes_and_repeated_picture_loss_do_not_cause_keyframe_storms(self):
        class Fake: codec = object()
        self.encoding._encoder = Fake()
        choose = self.encoding._choose_bitrate
        self.assertEqual(choose(4_000_000, False), (4_000_000, False))
        self.time.now += 20
        self.assertEqual(choose(3_000_000, False), (4_000_000, False))
        self.assertEqual(choose(4_000_000, True), (4_000_000, True))
        self.assertEqual(choose(4_000_000, True), (4_000_000, False))
        self.time.now += 1.1  # The deferred request is still answered.
        self.assertEqual(choose(4_000_000, False), (4_000_000, True))
        self.time.now += 4
        self.assertEqual(choose(1_000_000, False), (1_000_000, False))


class ConsentTests(unittest.IsolatedAsyncioTestCase):
    async def run_loop(self, reply):
        time, closed = Time(), []
        class Protocol:
            async def request(self, *args, **kwargs): await reply(time, kwargs)
        class Pair: protocol = Protocol(); remote_addr = ('127.0.0.1', 1)
        class Connection:
            _nominated = {1: Pair()}; remote_password = 'x'; _query_consent_task = None
            def build_request(self, pair, nominate): return None
            async def close(self): closed.append(time.now)
        task = asyncio.create_task(_consent_loop(Connection(), time, time.sleep)())
        for _ in range(200):
            await asyncio.sleep(0)
            if closed or time.now > 300: break
        task.cancel()
        return closed

    async def test_slow_replies_keep_consent_and_silence_ends_it(self):
        async def slow(time, options):
            self.assertGreaterEqual(options['retransmissions'], 3); time.now += 3
        self.assertEqual(await self.run_loop(slow), [])
        async def silent(time, options):
            time.now += 7.5; raise stun.TransactionTimeout()
        closed = await self.run_loop(silent)
        self.assertEqual(len(closed), 1)
        self.assertGreaterEqual(closed[0] - 10, CONSENT_TIMEOUT)


class RealPeerTests(unittest.IsolatedAsyncioTestCase):
    async def test_bundled_media_flows_through_the_paced_transport_and_probes_are_answered(self):
        viewer, host = (RTCPeerConnection(RTCConfiguration(iceServers=[])) for _ in range(2))
        received = asyncio.get_running_loop().create_future()
        viewer.on('track', lambda track: track.kind == 'video' and received.set_result(track))
        encoding = None
        try:
            viewer.addTransceiver('video', direction='recvonly'); viewer.addTransceiver('audio', direction='recvonly')
            viewer.createDataChannel('control')
            await viewer.setLocalDescription(await viewer.createOffer())
            await host.setRemoteDescription(RTCSessionDescription(viewer.localDescription.sdp, 'offer'))
            sender = host.addTrack(VideoStreamTrack())
            from aiortc import AudioStreamTrack
            host.addTrack(AudioStreamTrack())
            encoding = install_video_encoding(sender, QualitySettings(), remote_sdp=host.remoteDescription.sdp)
            install_consent_tolerance(host)
            await host.setLocalDescription(await host.createAnswer())
            await viewer.setRemoteDescription(RTCSessionDescription(host.localDescription.sdp, 'answer'))
            track = await asyncio.wait_for(received, 5)
            for _ in range(5): await asyncio.wait_for(track.recv(), 10)
            self.assertIsInstance(sender.transport, PacedVideoTransport)
            for _ in range(100):
                if encoding._monitor.measured: break
                await asyncio.sleep(.05)
            self.assertTrue(encoding._monitor.measured)
        finally:
            if encoding: encoding.close()
            await host.close(); await viewer.close()


if __name__ == '__main__':
    unittest.main()
