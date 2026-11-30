"""Observe process-tree memory and request reclamation under system pressure."""
import time

class MemoryGuard:
    def __init__(self,pid,memory_gb,psutil_module=None,clock=time.monotonic,available_only=False,pressure_path=None,memory_root=None,hard_limit_bytes=None):
        if psutil_module is None:
            import psutil as psutil_module
        self.psutil=psutil_module;self.process=psutil_module.Process(pid);self.clock=clock
        first=self.process.memory_info();self.metric='private' if hasattr(first,'private') else 'rss'
        physical=psutil_module.virtual_memory().total
        self.limit=(getattr(first,self.metric)+psutil_module.virtual_memory().available) if available_only else min((1.5*float(memory_gb)+1)*1024**3,.85*physical)
        self.pressure_path=pressure_path;self.pressure_count=0;self.budget=None;self.last_available=None;self.last_reserve=None
        if pressure_path:
            from .memory_budget import MemoryBudget
            self.budget=MemoryBudget(memory_root)
        self.hard_limit_bytes=hard_limit_bytes;self.hard_over_count=0
        self.next_check=0.;self.over_count=0;self.last_bytes=0;self.peak_bytes=0
    def check(self):
        now=self.clock()
        if now<self.next_check:return None
        self.next_check=now+.5
        try:processes=[self.process,*self.process.children(recursive=True)]
        except self.psutil.NoSuchProcess:return None
        rss=0
        for process in processes:
            try:rss+=getattr(process.memory_info(),self.metric)
            except (self.psutil.NoSuchProcess,self.psutil.AccessDenied):continue
        self.last_bytes=rss;self.peak_bytes=max(self.peak_bytes,rss)
        if self.hard_limit_bytes is not None:
            self.hard_over_count=self.hard_over_count+1 if rss>self.hard_limit_bytes else 0
            if self.hard_over_count>=4:return f'Расчёт превысил выделенный сервером бюджет ОЗУ: {rss/1024**3:.2f} > {self.hard_limit_bytes/1024**3:.2f} ГиБ. Частичные результаты сохранены.'
        if not self.pressure_path:self.over_count=self.over_count+1 if rss>self.limit else 0
        if self.pressure_path:
            from pathlib import Path
            from .project_store import atomic_json
            available=self.last_available=self.budget.provider();reserve=self.last_reserve=self.budget.reserve(available)
            low=available is not None and available<reserve
            critical=available is not None and available<reserve/4
            self.pressure_count=self.pressure_count+1 if critical else 0
            # Low headroom requests reclamation; it is not a per-job cap.
            # Let workers spill before declaring persistent critical pressure.
            if low:
                try:atomic_json(self.pressure_path,{'critical':False,'available_bytes':available,'reserve_bytes':reserve,'time':time.time()})
                except OSError:pass
            else:
                try:Path(self.pressure_path).unlink(missing_ok=True)
                except OSError:pass
            if self.pressure_count>=6:
                return (f'Расчёт остановлен: доступная системная память остаётся критически низкой '
                        f'({available/1024**2:.0f} МиБ) после попытки выгрузки полей на диск. '
                        'Частичные результаты сохранены.')
        elif self.over_count>=3:
            return f'Расчёт остановлен: память процессов {rss/1024**3:.2f} ГиБ превышает защитный предел {self.limit/1024**3:.2f} ГиБ. Частичные результаты сохранены.'
        return None

    def snapshot(self):
        limit=self.hard_limit_bytes if self.hard_limit_bytes is not None else None if self.pressure_path else int(self.limit)
        return {'metric':self.metric,'limit_bytes':limit,'last_bytes':self.last_bytes,'peak_bytes':self.peak_bytes,
                'available_bytes':self.last_available,'reserve_bytes':self.last_reserve}
