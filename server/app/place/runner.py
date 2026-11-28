"""Bound expensive image analysis without queuing unlimited worker jobs."""
import asyncio
import threading
from .service import verify_place


class PlaceBusyError(Exception):
    pass


class PlaceRunner:
    def __init__(self, limit=2, timeout=60, worker=verify_place):
        self.limit = limit
        self.timeout = timeout
        self.worker = worker
        self.jobs = {}

    async def verify(self, place_id, image_path, polygon):
        # No await between checking capacity and reserving a slot.
        if len(self.jobs) >= self.limit:
            raise PlaceBusyError('장소 분석 중입니다. 잠시 후 다시 인증하세요')
        stop = threading.Event()
        task = asyncio.create_task(asyncio.to_thread(
            self.worker, place_id, image_path, polygon, cancel_event=stop))
        self.jobs[task] = stop
        task.add_done_callback(self._finished)
        try:
            return await asyncio.wait_for(asyncio.shield(task), self.timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            stop.set()
            # Keep the slot until the actual thread exits. Cancelling a wrapper
            # future cannot stop a running OpenCV operation.
            raise

    def _finished(self, task):
        self.jobs.pop(task, None)
        if not task.cancelled():
            task.exception()

    async def close(self):
        for stop in self.jobs.values():
            stop.set()
        await asyncio.gather(*list(self.jobs), return_exceptions=True)
