"""A bounded latest-value journal for the capture manifest and heartbeat."""
from threading import Condition, Thread
import logging
import time
import os
from pathlib import Path
import json

log = logging.getLogger(__name__)


class CaptureJournal:
    def __init__(self):
        self._condition = Condition()
        self._pending = {}
        self._closed = False
        self._thread = Thread(target=self._run, name='FGLab-capture-journal', daemon=True)
        self._thread.start()

    def put(self, path, row):
        with self._condition:
            if self._closed:
                return
            self._pending[Path(path)] = row
            self._condition.notify()

    def close(self):
        with self._condition:
            self._closed = True
            self._condition.notify()

    def wait(self):
        self.close()
        self._thread.join(timeout=2)
        if self._thread.is_alive():
            raise OSError('Не завершилась запись журнала теста.')

    def _run(self):
        failures = set()
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._closed or self._pending)
                if not self._pending:
                    return
                batch, self._pending = self._pending, {}
            for path, row in batch.items():
                # The next heartbeat/checkpoint replaces this value after a transient lock.
                temp = path.with_suffix(path.suffix + '.journal.tmp')
                try:
                    temp.write_text(json.dumps(row, ensure_ascii=False), encoding='utf-8')
                    for delay in (0,.01,.025,.05):
                        if delay:time.sleep(delay)
                        try:os.replace(temp,path);break
                        except PermissionError:
                            if os.name!='nt' or delay==.05:raise
                    failures.discard(path)
                except (OSError, ValueError, TypeError) as error:
                    if path not in failures:
                        log.warning('Журнал теста %s: %s', path.name, error)
                        failures.add(path)
                    try:
                        temp.unlink(missing_ok=True)
                    except OSError:
                        pass
