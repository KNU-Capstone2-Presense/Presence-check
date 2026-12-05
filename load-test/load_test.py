"""Full authentication load clients; does not modify server calibration."""
import argparse
import asyncio
import base64
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import ssl
import statistics
import time
from uuid import uuid4

import cv2
import numpy as np
from PIL import Image, ImageOps
from websockets.asyncio.client import connect


def read_session(path):
    if path.suffix.lower() == '.json':
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    else:
        image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError('QR image cannot be opened')
        raw, _, _ = cv2.QRCodeDetector().detectAndDecode(image)
        if not raw:
            raise ValueError('Cannot decode QR. Save the original QR PNG or supply session JSON.')
        data = json.loads(raw)
    if not isinstance(data, dict) or any(not isinstance(data.get(k), str) or not data[k] for k in ('session_id','place_id','token')):
        raise ValueError('Session must include session_id, place_id and token')
    return {k:data[k] for k in ('session_id','place_id','token')}


def prepare_image(path):
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert('RGB')
        image.thumbnail((1600,1600))
        output = io.BytesIO()
        image.save(output, format='JPEG', quality=88)
    raw = output.getvalue()
    if len(raw) > 4_000_000:
        raise ValueError('Prepared image exceeds server size limit')
    return {'mime_type':'image/jpeg','data_base64':base64.b64encode(raw).decode()}, len(raw)


async def authenticate_one(url, tls, session, image, student_id, timeout=90):
    attempt_id = str(uuid4())
    row = dict(attempt_id=attempt_id, student_id=student_id,
               started_at=datetime.now(timezone.utc).isoformat(), status='error', probes=0)
    started = time.perf_counter()
    try:
        async with asyncio.timeout(timeout):
            kwargs = {'ssl':tls} if url.startswith('wss://') else {}
            async with connect(url, compression=None, ping_interval=None, max_size=8*1024*1024,
                               open_timeout=min(10,timeout), close_timeout=2, **kwargs) as ws:
                row['connect_ms'] = (time.perf_counter()-started)*1000
                request_start = time.perf_counter()
                await ws.send(json.dumps(dict(type='auth_request', attempt_id=attempt_id,
                    student_id=student_id, image=image, **session)))
                while True:
                    message = json.loads(await ws.recv())
                    if message.get('attempt_id') != attempt_id:
                        raise ValueError('Unexpected attempt ID')
                    kind = message.get('type')
                    if kind == 'rtt_probe':
                        await ws.send(json.dumps(dict(type='rtt_echo', attempt_id=attempt_id,
                            probe_id=message['probe_id'], nonce=message['nonce'])))
                        row['probes'] += 1
                    elif kind == 'auth_received':
                        row['received_ms'] = (time.perf_counter()-request_start)*1000
                    elif kind == 'error':
                        row.update(status='server_error', error=message.get('message','Server error'))
                        break
                    elif kind == 'auth_result':
                        relay, place = message.get('relay',{}), message.get('place',{})
                        row.update(status='complete', decision=message.get('decision'),
                            rtt_ms=relay.get('rtt_ms'), relay_status=relay.get('status'),
                            threshold_ms=relay.get('threshold_ms'), place_status=place.get('status'),
                            place_reason=place.get('reason'), result=message)
                        break
                    else:
                        raise ValueError('Unexpected server message')
                row['auth_ms'] = (time.perf_counter()-request_start)*1000
    except asyncio.CancelledError:
        row.update(status='cancelled', error='Load test stopped')
        raise
    except TimeoutError:
        row.update(status='timeout', error='Authentication deadline exceeded')
    except Exception as exc:
        # Do not log request payloads, tokens or upstream response headers.
        row.update(status='connection_error', error=type(exc).__name__)
    finally:
        row['elapsed_ms'] = (time.perf_counter()-started)*1000
    return row


def summarize(rows):
    complete = [r for r in rows if r['status']=='complete']
    rtts = sorted(r['rtt_ms'] for r in complete if isinstance(r.get('rtt_ms'), (float,int)))
    times = sorted(r['auth_ms'] for r in complete)
    def stats(values):
        return {'median':statistics.median(values), 'p95':values[max(0, int(np.ceil(.95*len(values)))-1)]} if values else None
    return dict(attempts=len(rows), completed=len(complete), failed=len(rows)-len(complete),
                approved=sum(r.get('decision')=='approved' for r in complete),
                relay_suspected=sum(r.get('relay_status')=='suspected' for r in complete),
                place_inconclusive=sum(r.get('place_status')=='inconclusive' for r in complete),
                rtt_ms=stats(rtts), authentication_ms=stats(times))


async def run(args):
    session = read_session(args.qr)
    images = [prepare_image(path) for path in args.image]
    tls = ssl.create_default_context(cafile=str(args.ca) if args.ca else None) if args.url.startswith('wss://') else None
    run_id = datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:6]
    destination = args.output / run_id
    destination.mkdir(parents=True)
    rows = []
    # Tokens and input images are never copied into result files.
    config = dict(run_id=run_id, students=args.students, rounds=args.rounds, stagger_seconds=args.stagger,
                  pause_seconds=args.pause, timeout_seconds=args.timeout, route_label=args.label,
                  place_id=session['place_id'], session_id=session['session_id'], image_bytes=[size for _,size in images])
    (destination/'config.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'Output: {destination}\nVirtual students: {args.students}; rounds: {args.rounds}',flush=True)
    fields = ['round','attempt_id','student_id','started_at','status','decision','rtt_ms','relay_status',
              'threshold_ms','place_status','place_reason','probes','connect_ms','received_ms','auth_ms','elapsed_ms','error']
    with (destination/'results.jsonl').open('w',encoding='utf-8') as details, (destination/'results.csv').open('w',encoding='utf-8-sig',newline='') as table:
        writer=csv.DictWriter(table,fieldnames=fields,extrasaction='ignore');writer.writeheader()
        async def worker(number, round_number):
            await asyncio.sleep(number*args.stagger)
            row = await authenticate_one(args.url,tls,session,images[number%len(images)][0],
                                         f'LOAD-{run_id}-{number+1:03}',args.timeout)
            row['round']=round_number
            rows.append(row);details.write(json.dumps(row,ensure_ascii=False)+'\n');details.flush()
            writer.writerow(row);table.flush()
            print(f"[{round_number}/{args.rounds}] {number+1:03}: {row['status']} RTT={row.get('rtt_ms','-')}",flush=True)
        tasks=[]
        try:
            for round_number in range(1,args.rounds+1):
                tasks=[asyncio.create_task(worker(i,round_number)) for i in range(args.students)]
                await asyncio.gather(*tasks)
                if round_number<args.rounds:
                    await asyncio.sleep(args.pause)
        finally:
            for task in tasks:
                if not task.done():task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            summary=summarize(rows)
            summary['scheduled_attempts']=args.students*args.rounds
            summary['unrecorded_attempts']=summary['scheduled_attempts']-len(rows)
            (destination/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)


def arguments():
    parser=argparse.ArgumentParser(description='Concurrent QR attendance authentication load test')
    parser.add_argument('--url',default='wss://localhost:8443/ws')
    parser.add_argument('--qr',type=Path,required=True,help='Saved QR PNG or session JSON')
    parser.add_argument('--image',type=Path,action='append',required=True,help='Actual scene photo; repeat for multiple photos')
    parser.add_argument('--ca',type=Path,help='Demo CA PEM; omit for publicly trusted HTTPS')
    parser.add_argument('--students',type=int,default=5)
    parser.add_argument('--rounds',type=int,default=1)
    parser.add_argument('--stagger',type=float,default=0,help='Seconds between student starts')
    parser.add_argument('--pause',type=float,default=2,help='Seconds between complete rounds')
    parser.add_argument('--timeout',type=float,default=90)
    parser.add_argument('--label',default='direct',choices=['direct','relay'])
    parser.add_argument('--output',type=Path,default=Path(__file__).resolve().parent/'results')
    args=parser.parse_args()
    if not args.url.startswith(('ws://','wss://')):parser.error('URL must use ws:// or wss://')
    if not 1<=args.students<=200 or not 1<=args.rounds<=1000:parser.error('students: 1..200; rounds: 1..1000')
    if not all(np.isfinite(v) and v>=0 for v in (args.stagger,args.pause)) or not np.isfinite(args.timeout) or args.timeout<=0:parser.error('Invalid timing values')
    return args


if __name__=='__main__':
    try:
        asyncio.run(run(arguments()))
    except KeyboardInterrupt:
        print('Stopped. Completed results have been saved.')
    except (ValueError, OSError) as exc:
        raise SystemExit(f'Cannot start: {exc}')
