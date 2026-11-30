"""Ordered, coalescing persistence of already detached project snapshots."""
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import copy
class ProjectWriter:
    def __init__(self):self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='FGLab-save');self.lock=Lock();self.pending={};self.future=None
    def submit(self,store,payload,failed):
        with self.lock:
            self.pending[str(store.manifest)]=(store,copy.deepcopy(payload),failed)
            if self.future is None or self.future.done():self.future=self.pool.submit(self.drain)
    def drain(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.future=None;return
                key=next(iter(self.pending));store,payload,failed=self.pending.pop(key)
            try:
                from .project_store import atomic_json
                atomic_json(store.manifest,payload)
            except Exception as e:failed(str(e))
    def flush(self):
        while True:
            with self.lock:future=self.future
            if future is None:return
            future.result()
