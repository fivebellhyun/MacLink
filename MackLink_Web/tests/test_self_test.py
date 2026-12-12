"""Packaging guards: the build self-test's WebRTC handshake and the source launcher's file list."""
import ast
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

CONNECTOR = Path(__file__).resolve().parents[1] / 'connector'
sys.path.insert(0, str(CONNECTOR))
import menubar


class NeverOpens:
    """A peer whose data channel never opens, as when DTLS stalls after ICE."""
    closed = 0

    def __init__(self, configuration=None):
        self.localDescription = None

    def createDataChannel(self, label):
        return self

    def on(self, event, handler):
        return handler

    async def createOffer(self): return 'offer'
    async def createAnswer(self): return 'answer'
    async def setLocalDescription(self, description): self.localDescription = description
    async def setRemoteDescription(self, description): pass

    async def close(self):
        NeverOpens.closed += 1


class WebRtcSelfTestTests(unittest.TestCase):
    def test_local_data_channel_opens_without_contacting_ice_servers(self):
        import aiortc
        real = aiortc.RTCPeerConnection
        configurations = []

        def recording(configuration=None):
            configurations.append(configuration)
            return real(configuration)

        with patch.object(aiortc, 'RTCPeerConnection', recording):
            self.assertEqual(menubar.webrtc_self_test(timeout=15), 'ok')
        self.assertEqual(len(configurations), 2)
        self.assertTrue(all(configuration.iceServers == [] for configuration in configurations))

    def test_a_channel_that_never_opens_fails_the_self_test_and_closes_both_peers(self):
        import aiortc
        NeverOpens.closed = 0
        with patch.object(aiortc, 'RTCPeerConnection', NeverOpens):
            with self.assertRaisesRegex(RuntimeError, 'did not open'):
                menubar.webrtc_self_test(timeout=.05)
        self.assertEqual(NeverOpens.closed, 2)


class SourceLauncherTests(unittest.TestCase):
    def test_source_launcher_copies_every_local_module_its_programs_import(self):
        script = (CONNECTOR / 'Start-MacLink.command').read_text()
        copy = next(line for line in script.splitlines() if line.startswith('cp maclink.py '))
        copied = set(copy.split()[1:-1])
        local = {path.stem for path in CONNECTOR.glob('*.py')}
        needed, pending = set(), ['maclink', 'configure', 'autostart', 'diagnose']
        while pending:
            name = pending.pop()
            if name in needed:
                continue
            needed.add(name)
            for node in ast.walk(ast.parse((CONNECTOR / f'{name}.py').read_text())):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    modules = [node.module]
                else:
                    continue
                pending += [module.split('.')[0] for module in modules if module.split('.')[0] in local]
        self.assertEqual({f'{name}.py' for name in needed} - copied, set())


if __name__ == '__main__':
    unittest.main()
