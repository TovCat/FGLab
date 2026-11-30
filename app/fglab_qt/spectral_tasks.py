"""Qt-owned cancellable numerical work with GUI-thread delivery."""
from .workers import LatestWorker
from fglab_core.local_compute_control import register,outcome
class SpectralTask(LatestWorker):
    def __init__(self,widget,track=True):
        super().__init__(widget);self.widget=widget;self.track=track;self.callbacks=None;self.health=None;self.ready.connect(self.applied);self.failed.connect(self.failure)
        if track:register(self,lambda obj:not obj.idle(),lambda obj:obj.cancel(),app=widget)
    def submit(self,work,apply,failed):
        self.callbacks=apply,failed;self.health=outcome(self.widget,'begin') if self.track else None;return super().submit(work)
    def applied(self,value):
        try:
            if self.callbacks:self.callbacks[0](value)
            if self.track:outcome(self.widget,'success',token=self.health)
        except Exception as error:self.failure(error)
    def failure(self,error):
        if self.track:outcome(self.widget,'error',error,token=self.health)
        if self.callbacks:self.callbacks[1](error)
