import asyncio
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from app.config import load_settings
from app.network import parse_networks, student_peer_allowed
from app.main import student
from starlette.websockets import WebSocket


class NetworkTests(unittest.TestCase):
    def test_network_range_and_local_relay(self):
        networks = parse_networks('192.168.10.12/24')
        self.assertEqual(networks, ('192.168.10.0/24',))
        for host in ('192.168.10.30', '127.0.0.1', '::1', '::ffff:192.168.10.30'):
            self.assertTrue(student_peer_allowed(host, networks))
        for host in ('192.168.11.30', '10.0.0.1', '8.8.8.8', None, 'invalid'):
            self.assertFalse(student_peer_allowed(host, networks))

    def test_no_configuration_fails_closed_for_lan(self):
        self.assertFalse(student_peer_allowed('192.168.10.30', ()))
        self.assertTrue(student_peer_allowed('127.0.0.1', ()))
        with self.assertRaises(ValueError):
            parse_networks('0.0.0.0/0')

    def test_new_launch_uses_new_network(self):
        for address, expected in [('192.168.10.12/24', '192.168.10.0/24'), ('10.1.2.3/16', '10.1.0.0/16')]:
            with patch.dict(os.environ, {'ATTENDANCE_ALLOWED_NETWORKS':address}):
                self.assertEqual(load_settings().allowed_student_networks, (expected,))


class EndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_outside_peer_rejected_even_with_forged_forwarded_headers(self):
        sent = []
        async def send(message):
            sent.append(message)
        settings = SimpleNamespace(allowed_student_networks=('192.168.10.0/24',))
        scope = dict(type='websocket', client=('203.0.113.5',1234), headers=[(b'x-forwarded-for',b'192.168.10.30')], app=SimpleNamespace(state=SimpleNamespace(settings=settings,store=None)))
        ws = WebSocket(scope, AsyncMock(), send)
        with patch('app.main.authenticate', new_callable=AsyncMock) as authenticate:
            await student(ws)
            authenticate.assert_not_awaited()
        self.assertEqual(sent, [{'type':'websocket.close','code':1008,'reason':''}])

    async def test_inside_and_loopback_reach_authentication(self):
        for host in ('192.168.10.30','127.0.0.1'):
            settings = SimpleNamespace(allowed_student_networks=('192.168.10.0/24',))
            scope = dict(type='websocket',client=(host,1234),headers=[],app=SimpleNamespace(state=SimpleNamespace(settings=settings,store=None)))
            ws = WebSocket(scope, AsyncMock(), AsyncMock())
            with patch('app.main.authenticate', new_callable=AsyncMock) as authenticate:
                await student(ws)
                authenticate.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
