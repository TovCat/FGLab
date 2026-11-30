"""Persist supervisor diagnostics as well as the worker's stdout/stderr."""
from pathlib import Path
from datetime import datetime,timezone
from .project_store import atomic_json
import json


def record_exit(capture,code,guard=None,reason=None,cancelled=False,doctor=False):
    capture=Path(capture);stamp=datetime.now(timezone.utc).isoformat()
    snapshot=guard.snapshot() if guard is not None else None
    error=None
    if code and not cancelled:
        try:
            details=json.loads(capture.with_name('worker-error.json').read_text(encoding='utf8'))
            error=str(details['exception'])+': '+str(details['message'])
        except (OSError,ValueError,KeyError,TypeError):pass
    report={'timestamp':stamp,'returncode':code,'exit_hex':f'0x{code & 0xffffffff:08X}','cancelled':bool(cancelled),'stop_reason':reason,'error':reason or error,'memory':snapshot}
    lines=[]
    if snapshot:
        limit=snapshot['limit_bytes']
        detail=f"; предел {limit/1024**3:.3f} ГиБ" if limit is not None else '; контроль системного давления'
        if snapshot.get('available_bytes') is not None:
            detail+=f"; доступно {snapshot['available_bytes']/1024**2:.0f} МиБ"
        lines.append(f"Монитор памяти (справочно): пик {snapshot['peak_bytes']/1024**3:.3f} ГиБ{detail}; метрика {snapshot['metric']}.")
    if code:
        text='Остановлено пользователем.' if cancelled else 'Проверка движка не пройдена.' if doctor else 'Расчёт завершился с ошибкой; текущий результат неполный.'
        lines.append(f'{text} Код {report["exit_hex"]}.')
    else:lines.append('Процесс расчёта завершён. Код 0x00000000.')
    # Append only AFTER the child exits: two writers must not race or overwrite
    # each other's byte offsets in its redirected stdout file on Windows.
    with capture.open('a',encoding='utf8') as stream:
        stream.write('\n')
        if reason:stream.write(f'[{stamp}] {reason}\n')
        if error:stream.write(f'[{stamp}] Причина ошибки: {error}\n')
        for line in lines:stream.write(f'[{stamp}] {line}\n')
        if reason or error:
            from .task_messages import event
            event(lambda line:stream.write(line+'\n'),'finish',status='failed',message='Ошибка: '+str(reason or error))
    atomic_json(capture.with_name('worker-exit.json'),report)
    return lines
