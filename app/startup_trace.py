"""Append-only startup trace; safe to import before Qt in the bootstrap."""
import json
import os
from pathlib import Path
from time import perf_counter_ns, time_ns
from uuid import uuid4


A = dict(zip((f'A{i:02}' for i in range(1, 9)), (
    'Проверка среды исполнения', 'Подготовка Python и Qt', 'Загрузка приложения',
    'Применение настроек', 'Создание оболочки FGLab', 'Подготовка редакторов и режимов',
    'Настройка интерфейса', 'Открытие выбора проекта',
)))
B = dict(zip((f'B{i:02}' for i in range(1, 11)), (
    'Открытие проекта', 'Восстановление состояния', 'Подготовка подвижности зарядов',
    'Подготовка экситонов', 'Подготовка межмолекулярного анализа', 'Подготовка постпроцессинга',
    'Проверка остальных режимов', 'Применение темы и проекта',
    'Готовность главного окна', 'Первый рабочий вид',
)))

CANVASES = {
    'structure': 'Подготовка холста 2D-структуры',
    'geometry': 'Подготовка холста 3D-геометрии',
    'molecule': 'Подготовка холста «Молекула»',
    'photophysics': 'Подготовка диаграммы фотофизики',
    'crystal': 'Подготовка холста «Кристалл»',
    'surface': 'Подготовка карт и холста поверхности',
    'shells': 'Подготовка оболочек рабочих режимов',
}
FORMS = {
    'polymer': 'Подготовка холста «Полимер»',
    'transport': B['B03'],
    'exciton': B['B04'],
    'intermol': B['B05'],
    'postprocessing': B['B06'],
}
CANVAS_NAMES = dict(zip((*CANVASES,*FORMS),(
    '2D-структура','3D-геометрия','Молекула','Фотофизика','Кристалл',
    'Поверхность','Оболочки режимов','Полимер','Подвижность зарядов','Экситоны',
    'Межмолекулярный анализ','Постпроцессинг',
)))


def trace_path():
    path = os.environ.get('FGLAB_STARTUP_TRACE')
    if path:
        return Path(path)
    log = os.environ.get('FGLAB_STARTUP_LOG')
    if log:
        return Path(log + '.startup.jsonl')
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local/state')
    path = base/'FGLab/logs/startup-last.jsonl'
    os.environ['FGLAB_STARTUP_TRACE'] = str(path)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
    return path


def record(phase, task, status, percent, label, **details):
    packet = dict(schema=1, phase=phase, task=task, status=status, percent=percent,
                  label=label, at_ns=perf_counter_ns(), wall_ns=time_ns(), pid=os.getpid(), **details)
    try:
        path = trace_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf8') as output:
            output.write(json.dumps(packet, ensure_ascii=False) + '\n')
    except OSError as error:
        print(f'FGLab: startup trace: {error}', flush=True)
    return packet


class Progress:
    def __init__(self, phase, tasks, observer, *, skipped=(), done=(), **context):
        self.phase, self.tasks, self.observer = phase, tasks, observer
        self.skipped, self.done = set(skipped), set(done)
        self.started = {}
        self.context = dict(attempt=uuid4().hex, **context)
        self.last_task = None

    @property
    def percent(self):
        return 100 * len(self.done) // (len(self.tasks) - len(self.skipped))

    def emit(self, task, status, *, label=None, step=None, **details):
        if task not in self.tasks:
            raise ValueError(task)
        if task in self.done and status != 'skipped':
            return
        final = task == next(reversed(self.tasks))
        if status == 'done':
            if final and set(self.tasks) - self.done - self.skipped != {task}:
                raise RuntimeError('Startup barrier reached before prerequisites.')
            self.done.add(task)
        if status == 'running':
            self.last_task = task
            self.started.setdefault(task, perf_counter_ns())
        if status in ('done', 'failed', 'cancelled') and task in self.started:
            details['duration_ms'] = (perf_counter_ns() - self.started.pop(task)) / 1e6
        percent = self.percent
        if step is not None:
            completed, total = step
            if status != 'running' or not 0 <= completed < total:
                raise ValueError(step)
            percent = (100 * (len(self.done) * total + completed)
                       // ((len(self.tasks) - len(self.skipped)) * total))
            details.update(step_index=completed+1, step_count=total)
        packet = record(self.phase, task, status, percent, label or self.tasks[task],
                        phase_complete=bool(final and status == 'done'), **self.context, **details)
        self.observer(packet)
        return packet
