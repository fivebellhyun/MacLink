"""Keep video from filling the network path that remote input also uses.

Video, sound and the control channel share one WebRTC transport. Over TURN/TLS
that transport ends in a single TCP stream: whatever is queued in the relay must
drain before the next input reply can arrive. aiortc 1.15.0 has no pacer, so one
keyframe used to enter that queue as a single burst of hundreds of kilobytes and
every reply behind it was late by hundreds of milliseconds to seconds.

PathMonitor measures the queue with the ICE connectivity checks every browser
already answers. PacedVideoTransport wraps one video sender's transport and makes
that sender's own loop wait, so a slow path lowers the frame rate (the next
capture is fresh) instead of building a backlog. RTCP, sound and control are
never delayed. No aiortc or aioice class is patched.
"""
from __future__ import annotations

import asyncio
import random
import time
from collections import deque

from aioice import stun
from aiortc.rtp import is_rtcp

MIN_PACING_BITRATE = 400_000
#: Sleep only after this much sending time has accumulated (seconds).
BURST = 0.005
#: Retransmissions may borrow at most this much future sending time (seconds).
RETRANSMIT_DEBT = 0.25
#: While the path holds this much delay (seconds), send at most the minimum rate.
QUEUE_HOLD = 0.08
#: While probes go unanswered the path is stalled: send nothing, but at most for this long.
MAX_HOLD, STALLED = 5.0, 0.5
PROBE_INTERVAL, IDLE_PROBE_INTERVAL = 0.1, 1.0
#: The unloaded round trip is the lowest of this window (seconds), so a new route is learned.
BASE_WINDOW = 10.0
#: A window counts as proven throughput only below this delay and retransmission share.
PROVEN_WINDOW, PROVEN_QUEUE, PROVEN_LOSS = 1.0, 0.05, 0.02
#: This retransmission share disproves an earlier throughput.
LOSSY = 0.1
CONSENT_INTERVAL = 5
CONSENT_TIMEOUT = 30


class PathMonitor:
    """Round trip and queueing delay of one nominated ICE pair."""

    def __init__(self, connection, on_sample=None, clock=time.monotonic, sleep=asyncio.sleep):
        self._connection = connection
        self._on_sample = on_sample
        self._clock, self._sleep = clock, sleep
        self._outstanding = {}
        self._base = None
        self._samples = deque()
        self._answered_at = float('-inf')
        self._last = 0.0
        self._sent = 0
        self._answered = -1
        self._active_at = float('-inf')
        self._probes = set()
        self._task = None

    def start(self):
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    def close(self):
        for task in (self._task, *self._probes):
            if task is not None:
                task.cancel()

    def media_sent(self):
        self._active_at = self._clock()

    @property
    def measured(self):
        return self._base is not None

    @property
    def stalled(self):
        return self._clock() - self._answered_at > STALLED

    def queue(self):
        """Seconds of delay above the unloaded round trip, including replies still overdue."""
        if self._base is None:
            return 0.0
        overdue = self._clock() - min(self._outstanding.values()) if self._outstanding else 0.0
        return max(0.0, max(self._last, overdue) - self._base)

    def sent(self):
        number, self._sent = self._sent, self._sent + 1
        self._outstanding[number] = self._clock()
        return number

    def answered(self, number):
        started = self._outstanding.pop(number, None)
        # A later probe already returned: this reply was reordered or retransmitted.
        if started is None or number < self._answered:
            return
        self._answered = number
        # The path is a FIFO, so older unanswered probes were lost, not delayed.
        for older in [item for item in self._outstanding if item < number]:
            del self._outstanding[older]
        now = self._clock()
        self._last = rtt = now - started
        self._answered_at = now
        while self._samples and (self._samples[-1][1] >= rtt):
            self._samples.pop()
        self._samples.append((now, rtt))
        while now - self._samples[0][0] > BASE_WINDOW:
            self._samples.popleft()
        self._base = self._samples[0][1]
        if self._on_sample is not None:
            self._on_sample(self.queue(), rtt)

    async def _probe(self):
        pair = next(iter(self._connection._nominated.values()), None)
        if pair is None:
            return
        number = self.sent()
        try:
            await pair.protocol.request(
                self._connection.build_request(pair, nominate=False), pair.remote_addr,
                integrity_key=self._connection.remote_password.encode('utf8'), retransmissions=2)
            self.answered(number)
        except (stun.TransactionError, ConnectionError, OSError):
            pass
        finally:
            self._outstanding.pop(number, None)

    async def _run(self):
        while True:
            if len(self._probes) < 64:
                task = asyncio.create_task(self._probe())
                self._probes.add(task)
                task.add_done_callback(self._probes.discard)
            started = self._clock()
            while True:
                await self._sleep(PROBE_INTERVAL)
                if self._clock() - self._active_at < 1 or self._clock() - started >= IDLE_PROBE_INTERVAL:
                    break


class PacedVideoTransport:
    """Delegate to an RTCDtlsTransport, pacing the RTP packets of one sender."""

    def __init__(self, transport, bitrate, is_media_task, monitor, on_throughput=None, on_loss=None, clock=time.monotonic, sleep=asyncio.sleep):
        self._transport = transport
        self._bitrate = bitrate
        self._is_media_task = is_media_task
        self._monitor = monitor
        self._on_throughput = on_throughput
        self._on_loss = on_loss
        self._clock, self._sleep = clock, sleep
        self._next = clock()
        self._new_window()

    def __getattr__(self, name):
        return getattr(self._transport, name)

    def _new_window(self):
        self._window_at, self._window_bytes, self._window_repeats = self._clock(), 0, 0
        self._window_queue = 0.0

    def _account(self, size, media):
        self._window_queue = max(self._window_queue, self._monitor.queue())
        if media:
            self._window_bytes += size
        else:
            self._window_repeats += size
        elapsed = self._clock() - self._window_at
        if elapsed >= PROVEN_WINDOW:
            if (self._on_throughput is not None and self._monitor.measured and self._window_queue < PROVEN_QUEUE
                    and self._window_repeats <= self._window_bytes * PROVEN_LOSS):
                self._on_throughput(self._window_bytes * 8 / elapsed)
            elif self._on_loss is not None and self._window_repeats > self._window_bytes * LOSSY:
                self._on_loss()
            self._new_window()

    async def _send_rtp(self, data):
        if is_rtcp(data):
            await self._transport._send_rtp(data)
            return
        now = self._clock()
        self._next = max(self._next, now)
        media = self._is_media_task()
        # NACKs are handled by the task that also receives remote input. It must
        # never wait here, so a retransmission either fits the budget or is dropped.
        if not media and self._next - now > RETRANSMIT_DEBT:
            self._account(len(data), media)
            return
        await self._transport._send_rtp(data)
        self._monitor.media_sent()
        self._account(len(data), media)
        self._next += len(data) * 8 / max(MIN_PACING_BITRATE, self._bitrate())
        if not media:
            return
        # Wait after sending: the next packet's abs-send-time is stamped when it leaves.
        delay = self._next - self._clock()
        if delay > BURST:
            await self._sleep(delay)
        # Something else may cause the delay, so an answering path always gets the minimum rate.
        held, trickle = self._clock(), len(data) * 8 / MIN_PACING_BITRATE
        while (self._monitor.queue() > QUEUE_HOLD
               and self._clock() - held < (MAX_HOLD if self._monitor.stalled else trickle)):
            await self._sleep(0.01)
            self._monitor.media_sent()


def ice_connection(transport):
    connection = getattr(getattr(transport, 'transport', None), '_connection', None)
    if not all(hasattr(connection, name) for name in ('query_consent', '_nominated', 'build_request', '_query_consent_task', 'remote_password')):
        raise RuntimeError('Unsupported aioice interface; connection setup stopped.')
    return connection


def install_consent_tolerance(pc):
    """Let a slow path stay connected for the 30 seconds RFC 7675 allows.

    aioice 0.10.2 counts every consent reply slower than 500 ms as lost and closes
    the connection after six of them, even though all of the replies do arrive.
    Call before setLocalDescription() starts ICE.
    """
    transports = [sender.transport for sender in pc.getSenders()]
    if pc.sctp is not None:
        transports.append(pc.sctp.transport)
    for connection in {id(item): item for item in map(ice_connection, transports)}.values():
        connection.query_consent = _consent_loop(connection)


def _consent_loop(connection, clock=time.monotonic, sleep=asyncio.sleep):
    async def query_consent():
        confirmed = clock()
        while True:
            await sleep(CONSENT_INTERVAL * (0.8 + 0.4 * random.random()))
            for pair in list(connection._nominated.values()):
                try:
                    # Three retransmissions wait up to 7.5 s for one transaction's reply.
                    await pair.protocol.request(
                        connection.build_request(pair, nominate=False), pair.remote_addr,
                        integrity_key=connection.remote_password.encode('utf8'), retransmissions=3)
                    confirmed = clock()
                except stun.TransactionError:
                    pass
            if clock() - confirmed >= CONSENT_TIMEOUT:
                connection._query_consent_task = None
                await connection.close()
                return
    return query_consent
