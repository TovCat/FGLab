"""Asynchronous scientific process with a disk log and bounded UI messages.

Completion is owned by QProcess.finished/errorOccurred, never by nested DONE
events in scientific stdout. Every start creates its log before spawning.
"""
import codecs
import os
from pathlib import Path
import signal
import sys
import time
from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal
from fglab_core.task_messages import TaskState
from .ui_metrics import job_event


class CalculationJob(QObject):
    lines = Signal(object)
    progress = Signal(object)
    finished = Signal(object)
    settled = Signal()
    MAX_LINE = 16384
    MAX_BATCH = 300

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.process.started.connect(self._started)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._flush)
        self.kill_timer = QTimer(self)
        self.kill_timer.setSingleShot(True)
        self.kill_timer.timeout.connect(self._kill_tree)
        self.child_timer=QTimer(self);self.child_timer.setInterval(20);self.child_timer.timeout.connect(self._children_settled)
        self._cancel_children=[]
        self.task = TaskState()
        self.active = False
        self._killers = []
        self._pid = 0
        self._log = None

    def start(self, request_path, log_path):
        entry = Path(__file__).with_name('job_entry.py')
        python=Path(sys.executable)
        if python.name.lower()=='pythonw.exe':python=python.with_name('python.exe')
        self.start_process(python, ['-u', str(entry), '--molecule', str(request_path)], log_path)

    def start_process(self, program, arguments, log_path):
        """Explicit low-level boundary also used by isolated process tests."""
        if not self.idle():
            raise RuntimeError('Дождитесь завершения текущего задания.')
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = self.log_path.open('wb', buffering=0)
        self._log.write('FGLab · журнал запуска\n'.encode('utf8'))
        self._decoder = codecs.getincrementaldecoder('utf8')(errors='replace')
        self._pending = ''
        self._batch = []
        self._markers = []
        self._pid = 0
        self._cancelled = False
        self._cancel_children=[]
        self._error_text = ''
        self.started_at = time.monotonic()
        self._metric_start=job_event("local_scientific_process","start")
        self.task.reset('Расчёт молекулы')
        self.active = True
        env = QProcessEnvironment.systemEnvironment()
        env.insert('PYTHONIOENCODING', 'utf-8')
        env.insert('PYTHONUNBUFFERED', '1')
        env.insert('FGLAB_WORKER', '1')
        if os.environ.get('FGLAB_SCIENTIFIC_PATH'):
            env.insert('PATH',os.environ['FGLAB_SCIENTIFIC_PATH'])
        env.insert('FGLAB_LOG', str(self.log_path.with_name('bootstrap.log')))
        env.insert('FGLAB_WORKER_ERROR', str(self.log_path.with_name('worker-error.json')))
        self.process.setProcessEnvironment(env)
        self.process.setProgram(str(program))
        self.process.setArguments([str(a) for a in arguments])
        self.process.start()
        self.timer.start()

    def _read(self):
        data = bytes(self.process.readAllStandardOutput())
        if not data or self._log is None:
            return
        try:
            self._log.write(data)
        except OSError as error:
            self._error_text = 'Не удалось записать журнал: ' + str(error)
            self.cancel()
        self._consume(self._decoder.decode(data))

    def _started(self):
        self._pid = int(self.process.processId())
        job_event("local_scientific_process","spawned",child_pid=self._pid)
        if self._cancelled:
            # A close/cancel can arrive while QProcess is still Starting.
            self._cancelled = False
            self.cancel()

    def _consume(self, text):
        # Process the chunk without retaining unbounded unterminated lines.
        for piece in text.splitlines(keepends=True):
            self._pending += piece
            while len(self._pending) > self.MAX_LINE:
                self._line(self._pending[:self.MAX_LINE])
                self._pending = self._pending[self.MAX_LINE:]
            if self._pending.endswith(('\n', '\r')):
                self._line(self._pending.rstrip('\r\n'))
                self._pending = ''

    def _line(self, line):
        self.task.accept(line)
        if line.startswith('MOLECULE_DONE '):
            self._markers = [line[len('MOLECULE_DONE '):].strip()]
        self._batch.append(line)
        if len(self._batch) >= self.MAX_BATCH:
            self._flush()

    def _flush(self):
        if self._batch:
            batch, self._batch = self._batch, []
            self.lines.emit(batch)
        self.progress.emit({'phase': self.task.PHASES.get(self.task.phase, self.task.phase),
                            'message': self.task.message, 'completed': self.task.completed,
                            'total': self.task.total, 'elapsed': time.monotonic()-self.started_at,
                            'cancelled': self._cancelled})

    def _error(self, error):
        self._error_text = self.process.errorString()
        if error == QProcess.ProcessError.FailedToStart:
            self._finish(-1, False)

    def _finished(self, code, status):
        self._finish(code, status == QProcess.ExitStatus.NormalExit)

    def _finish(self, code, normal):
        if not self.active:
            return
        self._read()
        self._consume(self._decoder.decode(b'', final=True))
        if self._pending:
            self._line(self._pending)
            self._pending = ''
        self.timer.stop()
        self.active = False
        self._flush()
        self._log.close()
        self._log = None
        # Keep the escalation timer alive after parent exit: a native child can
        # outlive the Python process that received SIGTERM.
        job_event("local_scientific_process","finish",start=self._metric_start,status="cancelled" if self._cancelled else "failed" if code or not normal or self._error_text else "ok",return_code=code)
        self.finished.emit({'ok': normal and code == 0 and not self._cancelled and not self._error_text,
                            'exit_code': code, 'cancelled': self._cancelled,
                            'error': self._error_text, 'log': str(self.log_path),
                            'folders': tuple(self._markers)})
        if self.idle():self.settled.emit()

    def cancel(self):
        if not self.active or self._cancelled:
            return
        self._cancelled = True
        self.task.status = 'stopping'
        self._pid = int(self.process.processId())
        if os.name!='nt':
            try:
                import psutil
                self._cancel_children=psutil.Process(self._pid).children(recursive=True)
            except ImportError:self._cancel_children=[]
            except Exception:self._cancel_children=[]
            if self._cancel_children:self.child_timer.start()
        if os.name == 'nt':
            self._kill_tree()
        else:
            self._signal_group(signal.SIGTERM)
            self.kill_timer.start(1500)

    def _signal_group(self, sig):
        for child in self._cancel_children:
            try:child.send_signal(sig)
            except Exception:pass
        if self._pid:
            try:
                os.killpg(self._pid, sig)
                return
            except ProcessLookupError:
                pass
        if self.active:
            self.process.kill() if sig == signal.SIGKILL else self.process.terminate()

    def _kill_tree(self):
        if os.name != 'nt':
            self._signal_group(signal.SIGKILL)
            if self.idle():self.settled.emit()
        elif self._pid:
            # No shell and no blocking wait on the GUI thread.
            killer = QProcess(self)
            self._killers.append(killer)
            killer.finished.connect(lambda *args, k=killer: self._killer_done(k))
            killer.errorOccurred.connect(lambda error, k=killer: self._killer_error(k, error))
            killer.start('taskkill', ['/PID', str(self._pid), '/T', '/F'])

    def _killer_done(self, killer):
        if killer in self._killers:
            self._killers.remove(killer)
        if self.active and killer.exitCode() != 0:
            self.process.kill()
        killer.deleteLater()
        if self.idle():self.settled.emit()

    def _killer_error(self, killer, error):
        if error == QProcess.ProcessError.FailedToStart:
            if self.active:
                self.process.kill()
            self._killer_done(killer)

    def _children_settled(self):
        import psutil
        remaining=[]
        for child in self._cancel_children:
            try:
                if child.is_running() and child.status()!=psutil.STATUS_ZOMBIE:remaining.append(child)
            except psutil.NoSuchProcess:pass
            except psutil.AccessDenied:remaining.append(child)
        self._cancel_children=remaining
        if not remaining:
            self.child_timer.stop()
            if self.idle():self.settled.emit()

    def idle(self):
        return not self.active and not self.kill_timer.isActive() and not self._killers and not self.child_timer.isActive()
