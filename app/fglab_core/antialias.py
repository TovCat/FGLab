"""Per-view adaptive AA policy. Core framebuffer ownership lives in gl_targets.

MSAA resolves on the GPU, without readback or changing a WGL pixel format.
The CPU editor uses a 2x supersampled image under the same timing policy.
"""
from collections import deque
import ctypes as ct
import math,statistics,weakref

MODES={'Авто (MSAA 4×)':'auto','Выключено':'off','MSAA 2×':'2','MSAA 4×':'4','MSAA 8×':'8'}
_LIVE=weakref.WeakSet()


def initial_settings():
    from .preferences import load
    return load()[0]


def configure_all(values):
    for policy in list(_LIVE):policy.configure(values)


class AdaptiveAA:
    def __init__(self,values=None,cpu=False,on_change=None):
        self.cpu=cpu;self.on_change=on_change;self.closed=False;self.configure(initial_settings() if values is None else values);_LIVE.add(self)
    def configure(self,values):
        self.mode=values.get('aa_mode','auto');self.automatic=bool(values.get('aa_adaptive',True));self.budget=float(values.get('aa_frame_ms',40.))
        self.requested=0 if self.mode=='off' else 2 if self.cpu else int(self.mode) if self.mode in ('2','4','8') else 4
        self.level=self.requested;self.actual=None;self.reason='';self.frames=0;self.samples=deque(maxlen=12);self.warmup=3
        if self.on_change and not self.closed:self.on_change()
    def reset_timing(self):self.samples.clear();self.warmup=3
    def cap(self,maximum):
        choices=[x for x in (8,4,2) if x<=maximum and x<=self.level]
        level=choices[0] if choices else 0
        if level!=self.level:self.level=level;self.reason='Ограничение видеодрайвера';self.reset_timing()
        return self.level
    def fail(self,message):
        self.level=0;self.actual=0;self.reason='Сглаживание недоступно: '+str(message);self.reset_timing()
    def observe(self,milliseconds):
        # Use measured completed rendering, never the interval between inputs.
        if not self.level or not self.automatic:return False
        if not math.isfinite(milliseconds) or milliseconds<0:return False
        if self.warmup:self.warmup-=1;return False
        self.samples.append(float(milliseconds))
        if len(self.samples)<12:return False
        if statistics.median(self.samples)>self.budget and sum(t>self.budget for t in self.samples)>=9:
            self.level=0 if self.cpu or self.level==2 else self.level//2;self.reason='Автоматически снижено: медленные кадры';self.reset_timing()
            if self.on_change and not self.closed:self.on_change()
            return True
        return False
    def description(self):
        text='выкл.' if not self.level else 'SSAA 2×' if self.cpu else f'MSAA {self.actual or self.level}×'
        return text+(' · '+self.reason if self.reason else '')
    def close(self):self.closed=True;self.on_change=None;_LIVE.discard(self)
