import asyncio
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from app.store import Store
from app.config import Settings, load_settings
from app.schemas import CollectionStart
from app.relay.collection import Collections
from app.place.runner import PlaceRunner, PlaceBusyError
from starlette.websockets import WebSocketDisconnect


class MigrationTests(unittest.TestCase):
    def test_legacy_data_preserved_and_only_known_samples_assigned(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            with sqlite3.connect(directory / 'attendance.sqlite3') as db:
                db.executescript('''
                    CREATE TABLE sessions (session_id TEXT PRIMARY KEY, place_id TEXT, token TEXT, created_at TEXT, expires_at TEXT, active INTEGER);
                    CREATE TABLE attempts (attempt_id TEXT PRIMARY KEY, session_id TEXT, student_id TEXT, created_at TEXT, status TEXT, result TEXT);
                    CREATE TABLE calibration_samples (attempt_id TEXT PRIMARY KEY, label TEXT, rtt_ms REAL);
                    CREATE TABLE collection_records (id TEXT PRIMARY KEY, run_id TEXT, label TEXT, purpose TEXT, result TEXT);
                    CREATE TABLE runtime_settings (key TEXT PRIMARY KEY, value TEXT);
                    INSERT INTO sessions VALUES ('s','cafe','token','2026-01-01','',1);
                    INSERT INTO attempts VALUES ('known','s','student','2026-01-01','complete','{}');
                    INSERT INTO calibration_samples VALUES ('known','direct',10), ('batch','relay',20);
                    INSERT INTO collection_records VALUES ('batch','run','relay','calibration','{}');
                    INSERT INTO runtime_settings VALUES ('calibration','{"threshold_ms":15}');
                ''')
            db.close()
            (directory / 'places').mkdir()
            (directory / 'places' / 'old.json').write_text(json.dumps({'place_id':'library'}))
            store = Store(directory)
            self.assertEqual(len(store.calibration_samples('cafe')), 1)
            archive = next(p['place_id'] for p in store.places() if p['place_id'].startswith('이전 데이터'))
            self.assertEqual(len(store.calibration_samples(archive)), 1)
            self.assertEqual(len(store.collection_records(archive)), 1)
            self.assertIn('library', [p['place_id'] for p in store.places()])
            self.assertIsNone(store.active_calibration('cafe'))
            with store.connection() as db:
                self.assertIsNotNone(db.execute("SELECT value FROM runtime_settings WHERE key='calibration'").fetchone())
            again = Store(directory)
            self.assertEqual(again.places(), store.places())
            self.assertEqual(len(again.calibration_samples('cafe')), 1)

    def test_obsolete_environment_threshold_does_not_affect_settings(self):
        with patch.dict(os.environ, {'RTT_THRESHOLD_MS':'invalid-old-value'}):
            self.assertIsNone(load_settings().threshold_ms)


class FakeSocket:
    def __init__(self):
        self.messages = []
        self.incoming = asyncio.Queue()

    async def send_json(self, value):
        self.messages.append(value)

    async def receive_text(self):
        value = await self.incoming.get()
        if isinstance(value, Exception):
            raise value
        return value


async def until(predicate):
    async with asyncio.timeout(2):
        while not predicate():
            await asyncio.sleep(.001)


class CollectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_resume_keeps_samples_label_and_original_threshold(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            store.save_calibration({'id':'original', 'threshold_ms':15}, 'cafe')
            collections = Collections()
            request = SimpleNamespace(place_id='cafe', student_id='student')
            socket = FakeSocket()
            thresholds = []

            async def measure(ws, record_id, settings):
                thresholds.append(settings.threshold_ms)
                if len(thresholds) == 2:
                    raise asyncio.TimeoutError()
                return {'rtt_ms':20, 'threshold_ms':settings.threshold_ms, 'status':'suspected'}

            with patch('app.relay.collection.measure_rtt', measure):
                task = asyncio.create_task(collections.connect(socket, request, store, Settings(Path(temp)), lambda *_: None))
                await until(lambda: bool(socket.messages))
                client_id = socket.messages[0]['client_id']
                run = collections.start(CollectionStart(place_id='cafe', client_id=client_id, label='relay', count=3, purpose='evaluation'), store)
                await task
                self.assertEqual(run['completed'], 1)
                self.assertEqual(run['status'], 'error')
                self.assertEqual(run['failures'], 1)
                self.assertIn('2초', run['message'])
                self.assertEqual(len(store.collection_records('cafe')), 1)
                self.assertFalse(collections.clients)

                store.save_calibration({'id':'changed', 'threshold_ms':100}, 'cafe')
                second = FakeSocket()
                task = asyncio.create_task(collections.connect(second, request, store, Settings(Path(temp)), lambda *_: None))
                try:
                    await until(lambda: bool(second.messages))
                    resumed = collections.start(CollectionStart(place_id='cafe', client_id=second.messages[0]['client_id'], label='direct', count=100, resume_run_id=run['id']), store)
                    await until(lambda: resumed['status']=='complete')
                    self.assertEqual(resumed['completed'], 3)
                    self.assertEqual(resumed['label'], 'relay')
                    self.assertEqual(resumed['purpose'], 'evaluation')
                    self.assertEqual(thresholds, [15,15,15,15])
                    self.assertEqual(len(store.collection_records('cafe')), 3)
                    self.assertEqual(store.calibration_samples('cafe'), [])
                finally:
                    await second.incoming.put(WebSocketDisconnect())
                    await asyncio.gather(task, return_exceptions=True)

    async def test_resume_rejects_other_place_or_student(self):
        collections = Collections()
        run_id = str(uuid4())
        collections.runs[run_id] = dict(place_id='cafe', status='error', completed=1, requested=2, student_id='one')
        collections.clients['client'] = dict(request=SimpleNamespace(place_id='cafe',student_id='two'),busy=False)
        with self.assertRaises(ValueError):
            collections.start(CollectionStart(place_id='cafe',client_id='client',label='direct',resume_run_id=run_id), None)
        with self.assertRaises(ValueError):
            collections.start(CollectionStart(place_id='other',client_id='client',label='direct',resume_run_id=run_id), None)


class RunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_keeps_capacity_until_worker_really_finishes(self):
        release = threading.Event()
        stopped = []

        def worker(*args, cancel_event):
            release.wait(2)
            stopped.append(cancel_event.is_set())
            return 'result'

        runner = PlaceRunner(limit=1, timeout=.02, worker=worker)
        try:
            with self.assertRaises(asyncio.TimeoutError):
                await runner.verify('cafe', None, None)
            with self.assertRaises(PlaceBusyError):
                await runner.verify('cafe', None, None)
            self.assertEqual(len(runner.jobs), 1)
        finally:
            release.set()
            await runner.close()
        await until(lambda: not runner.jobs)
        self.assertEqual(stopped, [True])
        self.assertEqual(await runner.verify('cafe', None, None), 'result')


if __name__ == '__main__':
    unittest.main()
