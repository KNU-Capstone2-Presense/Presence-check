import asyncio
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from PIL import Image
import qrcode
from websockets.asyncio.server import serve

spec=importlib.util.spec_from_file_location('load_test',Path(__file__).resolve().parents[1]/'load-test'/'load_test.py')
load=importlib.util.module_from_spec(spec);spec.loader.exec_module(load)


class InputTests(unittest.TestCase):
    def test_qr_and_photo_preparation(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            session=dict(session_id='session',place_id='classroom',token='secret')
            qrcode.make(json.dumps(session)).save(root/'qr.png')
            self.assertEqual(load.read_session(root/'qr.png'),session)
            Image.new('RGB',(2000,1000)).save(root/'photo.png')
            image,size=load.prepare_image(root/'photo.png')
            self.assertEqual(image['mime_type'],'image/jpeg')
            self.assertGreater(size,0)


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_clients_independent_echo_and_results(self):
        ids=set();connected=0;all_connected=asyncio.Event()
        async def handler(ws):
            nonlocal connected
            request=json.loads(await ws.recv());ids.add(request['attempt_id'])
            connected+=1
            if connected==5:all_connected.set()
            await all_connected.wait()
            for i in range(12):
                probe=dict(type='rtt_probe',attempt_id=request['attempt_id'],probe_id=str(i),nonce=str(i)+'nonce')
                await ws.send(json.dumps(probe))
                echo=json.loads(await ws.recv())
                self.assertEqual(echo,dict(probe,type='rtt_echo'))
            await ws.send(json.dumps(dict(type='auth_result',attempt_id=request['attempt_id'],decision='review',relay={'rtt_ms':10,'status':'within_bound','threshold_ms':20},place={'status':'inconclusive'})))
        async with serve(handler,'127.0.0.1',0) as server:
            url=f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}'
            rows=await asyncio.gather(*(load.authenticate_one(url,None,{'session_id':'s','place_id':'p','token':'t'},{},f'LOAD-{i}',5) for i in range(5)))
        self.assertEqual(len(ids),5)
        self.assertTrue(all(r['probes']==12 for r in rows))
        summary=load.summarize(rows)
        self.assertEqual(summary['completed'],5)
        self.assertEqual(summary['approved'],0)
        self.assertEqual(summary['place_inconclusive'],5)

    async def test_errors_are_not_counted_as_completed(self):
        async def handler(ws):
            request=json.loads(await ws.recv())
            await ws.send(json.dumps(dict(type='error',attempt_id=request['attempt_id'],message='Expired session')))
        async with serve(handler,'127.0.0.1',0) as server:
            row=await load.authenticate_one(f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}',None,{}, {}, 'LOAD',2)
        self.assertEqual(row['status'],'server_error')
        self.assertEqual(load.summarize([row])['failed'],1)


if __name__=='__main__':unittest.main()
